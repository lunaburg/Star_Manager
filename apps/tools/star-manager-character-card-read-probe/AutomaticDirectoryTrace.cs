using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using CharaCustom;

namespace StarManager.CharacterCardReadProbe
{
    internal enum DirectoryOperation
    {
        None,
        CreateList,
        BindRow,
        ReadPng,
        ConvertTexture,
    }

    internal readonly struct AutomaticDirectoryInvocation
    {
        internal readonly DirectoryOperation Operation;
        internal readonly long Started;

        internal AutomaticDirectoryInvocation(DirectoryOperation operation)
        {
            Operation = operation;
            Started = Stopwatch.GetTimestamp();
        }
    }

    internal sealed class AutomaticDirectoryTrace
    {
        private const double IdleMilliseconds = 1000;
        private const double MaximumMilliseconds = 10000;
        private const double SlowFrameMilliseconds = 17;
        private const int RetainedSlowFrames = 8;
        private readonly Func<int> frameNumber;
        private readonly Action<Dictionary<string, object>> record;
        private Sample active;
        private int bindingDepth;
        private int pngDepth;

        internal AutomaticDirectoryTrace(Func<int> frameNumber, Action<Dictionary<string, object>> record)
        {
            this.frameNumber = frameNumber;
            this.record = record;
        }

        internal bool IsActive => active != null;

        internal AutomaticDirectoryInvocation Begin(string methodName, object[] args)
        {
            switch (methodName)
            {
                case "CreateList":
                {
                    Sample sample = OpenFrame();
                    if (args != null && args.Length > 0 && args[0] is IList cards)
                    {
                        sample.TotalCards = cards.Count;
                        if (cards.Count > 0)
                        {
                            sample.ObserveDirectory(cards[0] as CustomCharaFileInfo);
                        }
                    }
                    return new AutomaticDirectoryInvocation(DirectoryOperation.CreateList);
                }
                case "SetData":
                {
                    Sample sample = OpenFrame();
                    if (sample.Frame.Directory == null && args != null && args.Length > 1)
                    {
                        sample.ObserveDirectory(ReflectionValue.Read(args[1], "info") as CustomCharaFileInfo);
                    }
                    bindingDepth++;
                    return new AutomaticDirectoryInvocation(DirectoryOperation.BindRow);
                }
                case "LoadPngBytes" when bindingDepth > 0:
                    pngDepth++;
                    return new AutomaticDirectoryInvocation(DirectoryOperation.ReadPng);
                case "ChangeTextureFromByte" when bindingDepth > 0:
                    return new AutomaticDirectoryInvocation(DirectoryOperation.ConvertTexture);
                default:
                    return default;
            }
        }

        internal void Complete(AutomaticDirectoryInvocation invocation, object result)
        {
            if (invocation.Operation == DirectoryOperation.None || active == null)
            {
                return;
            }

            long now = Stopwatch.GetTimestamp();
            double elapsed = Milliseconds(now - invocation.Started);
            switch (invocation.Operation)
            {
                case DirectoryOperation.CreateList:
                    active.CreateListCalls++;
                    active.CreateListMs += elapsed;
                    active.Frame.CreateListMs += elapsed;
                    active.LastActivity = now;
                    break;
                case DirectoryOperation.BindRow:
                    bindingDepth--;
                    active.BoundRows++;
                    active.BindRowsMs += elapsed;
                    active.Frame.BoundRows++;
                    active.Frame.BindRowsMs += elapsed;
                    active.LastActivity = now;
                    break;
                case DirectoryOperation.ReadPng:
                    // The stream and reader overloads can be nested within the same file read.
                    if (--pngDepth == 0)
                    {
                        active.PngCalls++;
                        active.PngBytes += (result as byte[])?.LongLength ?? 0;
                        active.PngReadMs += elapsed;
                        active.Frame.PngReadMs += elapsed;
                    }
                    break;
                case DirectoryOperation.ConvertTexture:
                    active.TextureCalls++;
                    active.TextureMs += elapsed;
                    active.MaxTextureMs = Math.Max(active.MaxTextureMs, elapsed);
                    active.Frame.TextureCalls++;
                    active.Frame.TextureMs += elapsed;
                    break;
            }
        }

        internal void Advance(int currentFrame, double previousFrameMs)
        {
            if (active.Frame.Number < currentFrame)
            {
                if (active.Frame.Number == currentFrame - 1 && previousFrameMs > 0)
                {
                    active.ObserveFrame(previousFrameMs);
                }
                active.Frame = new Frame { Number = -1 };
            }

            long now = Stopwatch.GetTimestamp();
            if (Milliseconds(now - active.LastActivity) >= IdleMilliseconds)
            {
                Flush("idle");
            }
            else if (Milliseconds(now - active.Started) >= MaximumMilliseconds && active.Frame.Number < 0)
            {
                Flush("interval");
            }
        }

        internal void Flush(string reason)
        {
            if (active == null)
            {
                return;
            }

            Sample sample = active;
            active = null;
            bindingDepth = 0;
            pngDepth = 0;
            record(sample.ToRecord(reason));
        }

        private Sample OpenFrame()
        {
            if (active == null)
            {
                active = new Sample();
            }

            int currentFrame = frameNumber();
            if (active.Frame.Number != currentFrame)
            {
                active.Frame = new Frame { Number = currentFrame };
            }
            return active;
        }

        private static double Milliseconds(long ticks)
        {
            return ticks * 1000d / Stopwatch.Frequency;
        }

        private static double Rounded(double value)
        {
            return Math.Round(value, 3);
        }

        private struct Frame
        {
            internal int Number;
            internal string Directory;
            internal double FrameMs;
            internal double CreateListMs;
            internal int BoundRows;
            internal double BindRowsMs;
            internal double PngReadMs;
            internal int TextureCalls;
            internal double TextureMs;

            internal Dictionary<string, object> ToRecord()
            {
                return new Dictionary<string, object>
                {
                    ["frame"] = Number,
                    ["directory"] = Directory,
                    ["frameMs"] = Rounded(FrameMs),
                    ["createListMs"] = Rounded(CreateListMs),
                    ["boundRows"] = BoundRows,
                    ["bindRowsMs"] = Rounded(BindRowsMs),
                    ["pngReadMs"] = Rounded(PngReadMs),
                    ["textureApplyCalls"] = TextureCalls,
                    ["textureApplyMs"] = Rounded(TextureMs),
                };
            }
        }

        private sealed class Sample
        {
            internal readonly DateTime StartedUtc = DateTime.UtcNow;
            internal readonly long Started = Stopwatch.GetTimestamp();
            internal long LastActivity;
            internal int? TotalCards;
            internal int CreateListCalls;
            internal double CreateListMs;
            internal int BoundRows;
            internal double BindRowsMs;
            internal int PngCalls;
            internal long PngBytes;
            internal double PngReadMs;
            internal int TextureCalls;
            internal double TextureMs;
            internal double MaxTextureMs;
            internal Frame Frame = new Frame { Number = -1 };
            private readonly HashSet<string> directories = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            private readonly List<Frame> slowest = new List<Frame>(RetainedSlowFrames);
            private int frameCount;
            private int slowFrameCount;
            private double maxFrameMs;

            internal Sample()
            {
                LastActivity = Started;
            }

            internal void ObserveDirectory(CustomCharaFileInfo card)
            {
                string path = card?.FullPath;
                if (string.IsNullOrEmpty(path))
                {
                    return;
                }
                int separator = Math.Max(path.LastIndexOf('\\'), path.LastIndexOf('/'));
                if (separator > 0)
                {
                    Frame.Directory = path.Substring(0, separator).Replace('/', '\\');
                    if (directories.Count < 16)
                    {
                        directories.Add(Frame.Directory);
                    }
                }
            }

            internal void ObserveFrame(double frameMs)
            {
                frameCount++;
                maxFrameMs = Math.Max(maxFrameMs, frameMs);
                if (frameMs < SlowFrameMilliseconds)
                {
                    return;
                }

                slowFrameCount++;
                Frame.FrameMs = frameMs;
                int position = 0;
                while (position < slowest.Count && slowest[position].FrameMs >= frameMs)
                {
                    position++;
                }
                if (position < RetainedSlowFrames)
                {
                    if (slowest.Count == RetainedSlowFrames)
                    {
                        slowest.RemoveAt(RetainedSlowFrames - 1);
                    }
                    slowest.Insert(position, Frame);
                }
            }

            internal Dictionary<string, object> ToRecord(string reason)
            {
                var frames = new List<object>(slowest.Count);
                foreach (Frame frame in slowest)
                {
                    frames.Add(frame.ToRecord());
                }
                string stoppedUtc = DateTime.UtcNow.ToString("O", CultureInfo.InvariantCulture);
                return new Dictionary<string, object>
                {
                    ["recordType"] = "directory_trace",
                    ["mode"] = "automatic",
                    ["utc"] = stoppedUtc,
                    ["startedUtc"] = StartedUtc.ToString("O", CultureInfo.InvariantCulture),
                    ["stoppedUtc"] = stoppedUtc,
                    ["stopReason"] = reason,
                    ["durationMs"] = Rounded(Milliseconds(LastActivity - Started)),
                    ["directories"] = directories,
                    ["totalCards"] = TotalCards,
                    ["createListCalls"] = CreateListCalls,
                    ["createListMs"] = Rounded(CreateListMs),
                    ["visibleRows"] = BoundRows,
                    ["bindRowsMs"] = Rounded(BindRowsMs),
                    ["pngCalls"] = PngCalls,
                    ["pngBytes"] = PngBytes,
                    ["pngReadMs"] = Rounded(PngReadMs),
                    ["textureApplyCalls"] = TextureCalls,
                    ["textureApplyMs"] = Rounded(TextureMs),
                    ["maxTextureApplyMs"] = Rounded(MaxTextureMs),
                    ["frameCount"] = frameCount,
                    ["slowFrameThresholdMs"] = SlowFrameMilliseconds,
                    ["slowFrameCount"] = slowFrameCount,
                    ["maxFrameMs"] = Rounded(maxFrameMs),
                    ["slowestFrames"] = frames,
                };
            }
        }
    }
}
