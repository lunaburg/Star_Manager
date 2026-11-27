using System;
using System.Collections;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading;
using UnityEngine;
using UnityEngine.Rendering;

namespace StarManager.Unity6Preview
{
    // One local pipe client, one outstanding command. Unity objects stay on the main thread.
    public sealed partial class PreviewApp
    {
        [Serializable]
        private sealed class EmbeddedCommand
        {
            public string action = "frame";
            public int width = 640;
            public int height = 480;
            public float dx;
            public float dy;
            public float zoom;
            public string background = "";
            public bool enabled;
            public bool waitForReady;
            public string requestPath;
        }

        [Serializable]
        private sealed class EmbeddedResponse
        {
            public bool ok = true;
            public bool ready;
            public string error = "";
            public string image = "";
            public string mime = "image/jpeg";
            public PreviewReport report;
        }

        private NamedPipeServerStream embeddedPipe;
        private readonly object embeddedLock = new object();
        private readonly AutoResetEvent embeddedReply = new AutoResetEvent(false);
        private string embeddedPending;
        private EmbeddedCommand embeddedWaitingFrame;
        private float embeddedFrameDeadline;
        private byte[] embeddedResult;
        private volatile bool embeddedDisconnected;
        private volatile bool embeddedStopped;
        private float parentCheckTime;
        private bool clothingLoadBoost;
        private int previousPreviewFrameRate;
        private int previousPreviewVSyncCount;
        private float clothingFirstFrameDeadline;
        private RenderTexture embeddedTexture;
        private Texture2D embeddedImage;

        private void StartEmbeddedServer()
        {
            if (!System.Text.RegularExpressions.Regex.IsMatch(request.pipeName, "^star-manager-preview-[a-f0-9]{32}$"))
                throw new ArgumentException("Invalid preview pipe name.");
            previewCamera.enabled = false;
            previewCamera.backgroundColor = LightBackgroundColor;
            embeddedPipe = new NamedPipeServerStream(request.pipeName, PipeDirection.InOut, 1,
                PipeTransmissionMode.Byte, PipeOptions.Asynchronous);
            var thread = new Thread(() =>
            {
                try
                {
                    embeddedPipe.WaitForConnection();
                    using (var reader = new StreamReader(embeddedPipe, new UTF8Encoding(false), false, 4096, true))
                    using (var writer = new BinaryWriter(embeddedPipe, new UTF8Encoding(false), true))
                    {
                        while (!embeddedStopped)
                        {
                            var line = new StringBuilder();
                            int ch;
                            while ((ch = reader.Read()) != -1 && ch != '\n')
                            {
                                if (line.Length > 16384) throw new InvalidDataException("Preview command too large.");
                                line.Append((char)ch);
                            }
                            if (ch == -1) break;
                            lock (embeddedLock) embeddedPending = line.ToString();
                            if (!embeddedReply.WaitOne(30000) || embeddedStopped) break;
                            byte[] response;
                            lock (embeddedLock) response = embeddedResult;
                            writer.Write(response.Length);
                            writer.Write(response);
                            writer.Flush();
                        }
                    }
                }
                catch (Exception) { /* Parent observes pipe closure and the Player log. */ }
                finally { embeddedDisconnected = true; }
            }) { IsBackground = true, Name = "Star Manager preview pipe" };
            thread.Start();
        }

        private void UpdateEmbedded()
        {
            if (embeddedDisconnected) { Application.Quit(); return; }
            if (!busy && !model && recentClothingBundle && Time.realtimeSinceStartup >= clothingBundleIdleDeadline)
                ReleaseRecentClothingBundle();
            if (clothingLoadBoost && !busy)
            {
                if (clothingFirstFrameDeadline == 0) clothingFirstFrameDeadline = Time.realtimeSinceStartup + 0.5f;
                else if (Time.realtimeSinceStartup >= clothingFirstFrameDeadline) EndEmbeddedClothingLoad();
            }
            if (Time.realtimeSinceStartup >= parentCheckTime)
            {
                parentCheckTime = Time.realtimeSinceStartup + 2;
                if (request.parentProcessId > 0)
                {
                    try
                    {
                        using (var parent = System.Diagnostics.Process.GetProcessById(request.parentProcessId))
                            if (parent.HasExited) Application.Quit();
                    }
                    catch (ArgumentException) { Application.Quit(); }
                }
            }
            var command = embeddedWaitingFrame;
            string json = null;
            if (command != null)
            {
                if (busy && report?.status != "error" && Time.realtimeSinceStartup < embeddedFrameDeadline) return;
                embeddedWaitingFrame = null;
            }
            else
            {
                lock (embeddedLock) { json = embeddedPending; embeddedPending = null; }
                if (json == null) return;
            }
            var response = new EmbeddedResponse { ready = !busy && model, report = report };
            try
            {
                if (command == null) command = JsonUtility.FromJson<EmbeddedCommand>(json);
                if (command == null) throw new ArgumentException("Invalid preview command.");
                if (json != null && busy && report?.status != "error" && command.waitForReady &&
                    (command.action == "frame" || command.action == "background"))
                {
                    embeddedWaitingFrame = command;
                    embeddedFrameDeadline = Time.realtimeSinceStartup + 3;
                    return;
                }
                if (command.action == "clear")
                {
                    if (busy) throw new InvalidOperationException("Unity preview is busy.");
                    StartCoroutine(ClearEmbedded());
                    return;
                }
                if (report != null && report.status == "error")
                    throw new InvalidOperationException(string.IsNullOrEmpty(report.errorMessage) ? "地图或模型加载失败，请重新尝试。" : report.errorMessage);
                if (command.action == "load")
                {
                    if (busy || !string.IsNullOrEmpty(request.bundlePath) || string.IsNullOrEmpty(command.requestPath))
                        throw new InvalidOperationException("Unity preview already has a load request, or the request path is missing.");
                    var next = PreviewRequest.FromArguments(new[] { "preview", "--request", command.requestPath, "--ipc-pipe", request.pipeName,
                        "--parent-pid", request.parentProcessId.ToString() });
                    if (string.IsNullOrEmpty(next.bundlePath)) throw new ArgumentException("Preview bundle path is missing.");
                    StartCoroutine(LoadGuarded(next));
                }
                else if (response.ready)
                {
                    switch (command.action)
                    {
                        case "orbit":
                            yaw += Mathf.Clamp(command.dx, -2000, 2000) * 0.3f;
                            if (!IsFemalePose) pitch = Mathf.Clamp(pitch + command.dy * 0.3f, -85, 85);
                            break;
                        case "pan":
                            target -= (previewCamera.transform.right * command.dx - previewCamera.transform.up * command.dy) * distance * 0.0012f;
                            break;
                        case "zoom": distance = Mathf.Clamp(distance * Mathf.Exp(Mathf.Clamp(command.zoom, -5, 5) * 0.12f), radius * 0.03f, radius * 100); break;
                        case "reset": FrameModel(); break;
                        case "inside":
                            if (report.contentType != "scene") throw new InvalidOperationException("当前资源不是地图场景。");
                            var bounds = new Bounds(report.modelBoundsCenter, report.modelBoundsSize);
                            target = bounds.center;
                            target.y = bounds.min.y + bounds.size.y * 0.42f;
                            distance = Mathf.Max(radius * 0.12f, 0.1f);
                            pitch = 0;
                            yaw = 25;
                            break;
                        case "fallback": SetFallback(command.enabled); break;
                        case "mannequin":
                            if (!report.mannequinAvailable) throw new InvalidOperationException("这件物品无法切换模特显示。");
                            mannequin.SetVisible(command.enabled);
                            UpdateMannequinFrame();
                            if (report.mannequinFittedRenderers > 0)
                            {
                                // Bone rebinds settle before the next frame, just as during initial load.
                                command.action = "frame";
                                embeddedWaitingFrame = command;
                                return;
                            }
                            break;
                        case "background": previewCamera.backgroundColor = command.background == "white" ? LightBackgroundColor : new Color(0.035f, 0.035f, 0.035f); break;
                        case "frame": case "capture": case "status": break;
                        default: throw new ArgumentException("Unknown preview command.");
                    }
                    UpdateCamera();
                    if (command.action != "status")
                    {
                        var png = command.action == "capture";
                        response.mime = png ? "image/png" : "image/jpeg";
                        response.image = Convert.ToBase64String(RenderEmbedded(png ? 512 : command.width, png ? 512 : command.height, png));
                        EndEmbeddedClothingLoad();
                    }
                }
            }
            catch (Exception error) { response.ok = false; response.error = error.Message; }
            ReplyEmbedded(response);
        }

        private IEnumerator ClearEmbedded()
        {
            EndEmbeddedClothingLoad();
            busy = true;
            var response = new EmbeddedResponse();
            AsyncOperation unloading = null;
            try
            {
                ClearModel();
                unloading = BeginUnloadMapScene();
            }
            catch (Exception error) { response.ok = false; response.error = error.Message; }
            if (unloading != null) yield return unloading;
            if (response.ok)
            {
                try
                {
                    ClearLoadedAssets();
                    clothingBundleIdleDeadline = Time.realtimeSinceStartup + BundleIdleSeconds;
                    messages.Clear();
                    report = null;
                    request = new PreviewRequest { pipeName = request.pipeName, parentProcessId = request.parentProcessId };
                    previewCamera.backgroundColor = LightBackgroundColor;
                }
                catch (Exception error) { response.ok = false; response.error = error.Message; }
            }
            yield return null;
            busy = false;
            ReplyEmbedded(response);
        }

        private void BeginEmbeddedClothingLoad()
        {
            previousPreviewFrameRate = Application.targetFrameRate;
            previousPreviewVSyncCount = QualitySettings.vSyncCount;
            clothingLoadBoost = true;
            clothingFirstFrameDeadline = 0;
            QualitySettings.vSyncCount = 0;
            Application.targetFrameRate = 120;
        }

        private void EndEmbeddedClothingLoad()
        {
            if (!clothingLoadBoost) return;
            Application.targetFrameRate = previousPreviewFrameRate;
            QualitySettings.vSyncCount = previousPreviewVSyncCount;
            clothingLoadBoost = false;
        }

        private void ReplyEmbedded(EmbeddedResponse response)
        {
            lock (embeddedLock) embeddedResult = Encoding.UTF8.GetBytes(JsonUtility.ToJson(response));
            embeddedReply.Set();
        }

        private byte[] RenderEmbedded(int width, int height, bool png)
        {
            width = Mathf.Clamp(width, 64, 1280);
            height = Mathf.Clamp(height, 64, 1280);
            if (!embeddedTexture || embeddedTexture.width != width || embeddedTexture.height != height)
            {
                ReleaseEmbeddedTexture();
                embeddedTexture = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32);
                embeddedImage = new Texture2D(width, height, TextureFormat.RGB24, false);
            }
            var previous = RenderTexture.active;
            try
            {
                previewCamera.rect = new Rect(0, 0, 1, 1);
                previewCamera.aspect = (float)width / height;
                RenderPreviewImage(embeddedTexture);
                RenderTexture.active = embeddedTexture;
                embeddedImage.ReadPixels(new Rect(0, 0, width, height), 0, 0);
                embeddedImage.Apply(false);
                return png ? embeddedImage.EncodeToPNG() : embeddedImage.EncodeToJPG(85);
            }
            finally { RenderTexture.active = previous; }
        }

        private void ReleaseEmbeddedTexture()
        {
            if (embeddedTexture) { embeddedTexture.Release(); Destroy(embeddedTexture); }
            if (embeddedImage) Destroy(embeddedImage);
        }

        private void StopEmbeddedServer()
        {
            EndEmbeddedClothingLoad();
            embeddedStopped = true;
            embeddedReply.Set();
            embeddedPipe?.Dispose();
            ReleaseEmbeddedTexture();
        }
    }
}
