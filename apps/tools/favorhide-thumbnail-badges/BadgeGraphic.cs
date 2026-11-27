using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace FavorHide.Badges
{
    // Geometry uses no font, texture, Sprite, or external asset. Only the icon
    // handles its clicks; hover and scrolling continue through the UI hierarchy.
    public sealed class BadgeGraphic : MaskableGraphic, IPointerClickHandler, IPointerDownHandler, IPointerUpHandler
    {
        internal bool Hidden;
        internal System.Action Clicked;
        private bool filled;
        private bool hiddenState;
        private bool pressed;

        internal void CancelPress() { pressed = false; }

        internal void SetHiddenState(bool value)
        {
            if (hiddenState == value) return;
            hiddenState = value;
            SetVerticesDirty();
        }

        internal void SetInteractive(bool value)
        {
            if (raycastTarget == value) return;
            raycastTarget = value;
            SetVerticesDirty();
        }

        internal void SetFilled(bool value)
        {
            if (filled == value) return;
            filled = value;
            SetVerticesDirty();
        }

        public void OnPointerDown(PointerEventData eventData)
        {
            pressed = raycastTarget && eventData.button == PointerEventData.InputButton.Left;
            eventData.Use();
        }
        public void OnPointerUp(PointerEventData eventData) { eventData.Use(); }
        public void OnPointerClick(PointerEventData eventData)
        {
            bool accepted = pressed && eventData.button == PointerEventData.InputButton.Left;
            pressed = false;
            eventData.Use();
            if (accepted) Clicked?.Invoke();
        }

        protected override void OnPopulateMesh(VertexHelper mesh)
        {
            mesh.Clear();
            Rect rect = GetPixelAdjustedRect();
            Vector2 center = rect.center;
            float scale = Mathf.Min(rect.width, rect.height) / 22f;
            if (raycastTarget) Disc(mesh, center, 10.5f * scale, new Color32(20, 25, 35, 238));
            Color32 ink = Hidden ? new Color32(245, 247, 252, 255) :
                filled ? new Color32(255, 216, 79, 255) : new Color32(245, 247, 252, 255);
            if (!Hidden)
            {
                for (int i = 0; i < 10; i++)
                {
                    float a = (90f + i * 36f) * Mathf.Deg2Rad;
                    float b = (90f + (i + 1) * 36f) * Mathf.Deg2Rad;
                    float ra = (i % 2 == 0 ? 7.5f : 3.3f) * scale;
                    float rb = (i % 2 == 0 ? 3.3f : 7.5f) * scale;
                    Vector2 start = center + new Vector2(Mathf.Cos(a), Mathf.Sin(a)) * ra;
                    Vector2 end = center + new Vector2(Mathf.Cos(b), Mathf.Sin(b)) * rb;
                    if (filled) Triangle(mesh, center, start, end, ink);
                    else Line(mesh, start, end, 1.5f * scale, ink);
                }
            }
            else
            {
                for (int i = 0; i < 12; i++)
                {
                    float t = i / 12f, next = (i + 1) / 12f;
                    for (int sign = -1; sign <= 1; sign += 2)
                        Line(mesh, center + new Vector2(-7f + 14f * t, sign * 4f * Mathf.Sin(t * Mathf.PI)) * scale,
                            center + new Vector2(-7f + 14f * next, sign * 4f * Mathf.Sin(next * Mathf.PI)) * scale,
                            1.35f * scale, ink);
                }
                Disc(mesh, center, 2.3f * scale, ink);
                if (hiddenState)
                {
                    Vector2 delta = new Vector2(6.5f, -6.5f) * scale;
                    Line(mesh, center - delta, center + delta, 3.5f * scale, new Color32(20, 25, 35, 255));
                    Line(mesh, center - delta, center + delta, 1.8f * scale, new Color32(255, 121, 133, 255));
                }
            }
        }

        private static void Disc(VertexHelper mesh, Vector2 center, float radius, Color32 ink)
        {
            for (int i = 0; i < 24; i++)
            {
                float a = i * Mathf.PI / 12f, b = (i + 1) * Mathf.PI / 12f;
                Triangle(mesh, center, center + new Vector2(Mathf.Cos(a), Mathf.Sin(a)) * radius,
                    center + new Vector2(Mathf.Cos(b), Mathf.Sin(b)) * radius, ink);
            }
        }

        private static void Line(VertexHelper mesh, Vector2 a, Vector2 b, float width, Color32 ink)
        {
            Vector2 d = b - a;
            Vector2 normal = new Vector2(-d.y, d.x).normalized * width * 0.5f;
            Triangle(mesh, a - normal, a + normal, b + normal, ink);
            Triangle(mesh, a - normal, b + normal, b - normal, ink);
        }

        private static void Triangle(VertexHelper mesh, Vector2 a, Vector2 b, Vector2 c, Color32 ink)
        {
            int first = mesh.currentVertCount;
            mesh.AddVert(new Vector3(a.x, a.y, 0), ink, Vector2.zero);
            mesh.AddVert(new Vector3(b.x, b.y, 0), ink, Vector2.zero);
            mesh.AddVert(new Vector3(c.x, c.y, 0), ink, Vector2.zero);
            mesh.AddTriangle(first, first + 1, first + 2);
        }
    }
}
