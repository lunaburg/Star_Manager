// Engine stand-ins for running the actual extension code without launching HS2.
// Harmony calls are recorded, not simulated as real runtime patch application.
using System.Reflection;

namespace UnityEngine
{
    public class Object
    {
        internal bool destroyed;
        public static void Destroy(Object obj)
        {
            if (obj is GameObject go)
            {
                foreach (Component child in go.components.ToArray()) Destroy(child);
                go.transform.parent?.children.Remove(go.transform);
            }
            else if (obj is Component component)
            {
                component.GetType().GetMethod("OnDestroy", BindingFlags.Instance | BindingFlags.NonPublic)?.Invoke(component, null);
                component.gameObject.components.Remove(component);
            }
            obj.destroyed = true;
        }
        public static bool operator ==(Object a, Object b) => ReferenceEquals(a, b) ||
            ((ReferenceEquals(a, null) || a.destroyed) && (ReferenceEquals(b, null) || b.destroyed));
        public static bool operator !=(Object a, Object b) => !(a == b);
        public override bool Equals(object obj) => ReferenceEquals(this, obj);
        public override int GetHashCode() => System.Runtime.CompilerServices.RuntimeHelpers.GetHashCode(this);
    }
    public class Component : Object
    {
        public GameObject gameObject;
        public Transform transform => gameObject.transform;
        public T GetComponent<T>() where T : Component => gameObject.GetComponent<T>();
        public T GetComponentInParent<T>() where T : Component
        {
            for (Transform current = transform; current != null; current = current.parent)
            {
                T result = current.gameObject.GetComponent<T>();
                if (result != null) return result;
            }
            return null;
        }
    }
    public class MonoBehaviour : Component
    {
        public bool enabled = true;
        public bool isActiveAndEnabled => enabled && gameObject.activeInHierarchy;
    }
    public class GameObject : Object
    {
        public readonly List<Component> components = new();
        public string name;
        public bool activeSelf = true;
        public bool activeInHierarchy => activeSelf && (transform.parent == null || transform.parent.gameObject.activeInHierarchy);
        public Transform transform;
        public GameObject(string name, params Type[] types)
        {
            this.name = name;
            transform = (Transform)AddComponent(types.Contains(typeof(RectTransform)) ? typeof(RectTransform) : typeof(Transform));
            foreach (Type type in types.Where(t => t != typeof(RectTransform))) AddComponent(type);
        }
        public T AddComponent<T>() where T : Component => (T)AddComponent(typeof(T));
        public Component AddComponent(Type type)
        {
            var component = (Component)Activator.CreateInstance(type);
            component.gameObject = this;
            components.Add(component);
            return component;
        }
        public T GetComponent<T>() where T : Component => components.OfType<T>().FirstOrDefault();
        public void SetActive(bool value) => activeSelf = value;
    }
    public class Transform : Component
    {
        public Transform parent;
        public readonly List<Transform> children = new();
        public void SetParent(Transform target, bool worldPositionStays)
        {
            parent?.children.Remove(this);
            parent = target;
            target?.children.Add(this);
        }
        public void SetAsLastSibling() { parent?.children.Remove(this); parent?.children.Add(this); }
    }
    public class RectTransform : Transform { public Vector2 anchorMin, anchorMax, pivot, anchoredPosition, sizeDelta; }
    public class CanvasRenderer : Component { }
    public struct Vector2
    {
        public float x, y;
        public Vector2(float x, float y) { this.x = x; this.y = y; }
        public static Vector2 zero => new(0, 0);
        public Vector2 normalized { get { float d = MathF.Sqrt(x * x + y * y); return d == 0 ? zero : new(x / d, y / d); } }
        public static Vector2 operator +(Vector2 a, Vector2 b) => new(a.x + b.x, a.y + b.y);
        public static Vector2 operator -(Vector2 a, Vector2 b) => new(a.x - b.x, a.y - b.y);
        public static Vector2 operator *(Vector2 a, float b) => new(a.x * b, a.y * b);
    }
    public struct Vector3 { public float x, y, z; public Vector3(float x, float y, float z) { this.x = x; this.y = y; this.z = z; } }
    public struct Color32 { public byte r, g, b, a; public Color32(byte r, byte g, byte b, byte a) { this.r = r; this.g = g; this.b = b; this.a = a; } }
    public struct Rect
    {
        public float width, height;
        public Vector2 center => new(width / 2, height / 2);
    }
    public static class Mathf
    {
        public const float PI = MathF.PI, Deg2Rad = MathF.PI / 180f;
        public static float Cos(float x) => MathF.Cos(x);
        public static float Sin(float x) => MathF.Sin(x);
        public static float Min(float x, float y) => MathF.Min(x, y);
    }
}
namespace UnityEngine.UI
{
    public class Image : UnityEngine.MonoBehaviour { public bool raycastTarget; }
    public class LayoutElement : UnityEngine.Component { public bool ignoreLayout; }
    public class MaskableGraphic : UnityEngine.MonoBehaviour
    {
        public bool raycastTarget, maskable;
        public UnityEngine.RectTransform rectTransform => (UnityEngine.RectTransform)transform;
        public UnityEngine.Rect GetPixelAdjustedRect() => new() { width = rectTransform.sizeDelta.x, height = rectTransform.sizeDelta.y };
        protected virtual void OnPopulateMesh(VertexHelper mesh) { }
        protected void SetVerticesDirty() { }
    }
    public sealed class VertexHelper
    {
        public readonly List<(UnityEngine.Vector3 point, UnityEngine.Color32 ink)> vertices = new();
        public readonly List<int> triangles = new();
        public int currentVertCount => vertices.Count;
        public void Clear() { vertices.Clear(); triangles.Clear(); }
        public void AddVert(UnityEngine.Vector3 point, UnityEngine.Color32 ink, UnityEngine.Vector2 uv) => vertices.Add((point, ink));
        public void AddTriangle(int a, int b, int c) { triangles.Add(a); triangles.Add(b); triangles.Add(c); }
    }
}
namespace UnityEngine.EventSystems
{
    public class PointerEventData
    {
        public enum InputButton { Left, Right, Middle }
        public InputButton button;
        public bool used;
        public void Use() => used = true;
    }
    public interface IPointerEnterHandler { void OnPointerEnter(PointerEventData data); }
    public interface IPointerExitHandler { void OnPointerExit(PointerEventData data); }
    public interface IPointerDownHandler { void OnPointerDown(PointerEventData data); }
    public interface IPointerUpHandler { void OnPointerUp(PointerEventData data); }
    public interface IPointerClickHandler { void OnPointerClick(PointerEventData data); }
}
namespace CharaCustom
{
    public class CustomSelectInfo { public int category, id; }
    public class CvsC_Clothes : UnityEngine.MonoBehaviour { }
    public class CvsH_Hair : UnityEngine.MonoBehaviour { }
    public class CustomSelectScrollController : UnityEngine.MonoBehaviour { public class ScrollData { public CustomSelectInfo info; } }
    public class CustomSelectScrollViewInfo : UnityEngine.MonoBehaviour
    {
        private RowInfo[] rows;
        public void SetRows(params RowInfo[] value) => rows = value;
        public void SetData(int column, CustomSelectScrollController.ScrollData data, Action<bool> click, Action<string, int> enter, Action exit) { }
        public class RowInfo { public UnityEngine.UI.Image imgThumb; }
    }
}
namespace BepInEx
{
    public class BaseUnityPlugin : UnityEngine.MonoBehaviour
    {
        public readonly Configuration.ConfigFile Config = new();
        public readonly Logging.ManualLogSource Logger = new();
    }
    public class BepInPlugin : Attribute { public BepInPlugin(string guid, string name, string version) { } }
    public class BepInDependency : Attribute { public BepInDependency(string guid, string version) { } }
    [AttributeUsage(AttributeTargets.Class, AllowMultiple = true)]
    public class BepInProcess : Attribute { public BepInProcess(string process) { } }
    public class PluginInfo { public BaseUnityPlugin Instance; }
}
namespace BepInEx.Bootstrap { public static class Chainloader { public static readonly Dictionary<string, BepInEx.PluginInfo> PluginInfos = new(); } }
namespace BepInEx.Logging
{
    public class ManualLogSource
    {
        public readonly List<string> Errors = new();
        public void LogInfo(object value) { }
        public void LogWarning(object value) { }
        public void LogError(object value) => Errors.Add(value.ToString());
    }
}
namespace BepInEx.Configuration
{
    public class ConfigEntry<T>
    {
        private T value;
        public T Value { get => value; set { this.value = value; SettingChanged?.Invoke(this, EventArgs.Empty); } }
        public event EventHandler SettingChanged;
    }
    public class ConfigFile
    {
        public ConfigEntry<T> Bind<T>(string section, string key, T value, object description) => new() { Value = value };
    }
    public class ConfigDescription { public ConfigDescription(string text, object range) { } }
    public class AcceptableValueRange<T> { public AcceptableValueRange(T min, T max) { } }
}
namespace HarmonyLib
{
    public class Harmony
    {
        public static readonly List<(MethodInfo target, string postfix)> Patches = new();
        public Harmony(string guid) { }
        public void Patch(MethodInfo target, HarmonyMethod postfix) => Patches.Add((target, postfix.Name));
        public void UnpatchSelf() => Patches.Clear();
    }
    public class HarmonyMethod { public string Name; public HarmonyMethod(Type type, string name) => Name = name; }
    public static class AccessTools
    {
        public static FieldInfo Field(Type type, string name) => type.GetField(name, BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static);
        public static MethodInfo Method(Type type, string name, Type[] args) => type.GetMethod(name, args);
    }
}
namespace HS2_FavorHide
{
    public static class FavorHideHooks
    {
        private static bool IsTargetController(CharaCustom.CustomSelectScrollController controller) =>
            controller.GetComponentInParent<CharaCustom.CvsC_Clothes>() != null;
    }

    // The adapter talks to this fixture through exactly the original reflection API.
    public static class FavorHideCore
    {
        public static readonly HashSet<string> Favorites = new(), Hidden = new();
        public static readonly Dictionary<int, (string guid, int category, int slot)> Identities = new();
        public static int Reads;
        public static int FavoriteToggles, HiddenToggles;
        public static void ToggleFavorite(CharaCustom.CustomSelectInfo item)
        {
            FavoriteToggles++;
            GetItemIdentity(item, out string guid, out int category, out int slot);
            string key = Key(guid, category, slot);
            if (!Favorites.Remove(key)) { Favorites.Add(key); Hidden.Remove(key); }
        }
        public static void ToggleHidden(CharaCustom.CustomSelectInfo item)
        {
            HiddenToggles++;
            GetItemIdentity(item, out string guid, out int category, out int slot);
            string key = Key(guid, category, slot);
            if (!Hidden.Remove(key)) { Hidden.Add(key); Favorites.Remove(key); }
        }
        public static void GetItemIdentity(CharaCustom.CustomSelectInfo info, out string guid, out int category, out int slot)
        {
            Reads++;
            if (Identities.TryGetValue(info.id, out var resolved)) { guid = resolved.guid; category = resolved.category; slot = resolved.slot; }
            else { guid = "[['BASE'GAME'ITEM']]"; category = info.category; slot = info.id; }
        }
        public static string Key(string guid, int category, int slot) => guid + ":" + category + ":" + slot;
        public static bool IsFavorited(string guid, int category, int slot) => Favorites.Contains(Key(guid, category, slot));
        public static bool IsHidden(string guid, int category, int slot) => Hidden.Contains(Key(guid, category, slot));
        public static void SaveFavorites() { }
        public static void SaveHidden() { }
    }
}
