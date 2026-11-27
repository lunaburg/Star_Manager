using CharaCustom;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace FavorHide.Badges
{
    public sealed class BadgeBinding : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler
    {
        private BadgesPlugin owner;
        private CustomSelectInfo item;
        private BadgeGraphic favorite;
        private BadgeGraphic hidden;
        private Image thumbnail;
        private bool originalRaycastTarget;
        private bool hovered, isFavorite, isHidden;

        internal void Bind(BadgesPlugin plugin, CustomSelectInfo info)
        {
            owner = plugin;
            if (thumbnail == null)
            {
                thumbnail = GetComponent<Image>();
                originalRaycastTarget = thumbnail.raycastTarget;
                // A thumbnail may originally be a non-raycast child of the Toggle.
                // Its parent Toggle still handles ordinary clicks and scrolling.
            }
            thumbnail.raycastTarget = true;
            if (favorite != null) favorite.CancelPress();
            if (hidden != null) hidden.CancelPress();
            item = info; // Always replace, including null when a recycled cell is cleared.
            plugin.Register(this);
            Refresh();
        }

        internal void Refresh()
        {
            if (owner == null) { Clear(); return; }
            try
            {
                isFavorite = isHidden = false;
                if (item != null && (owner.ShowFavorites.Value || owner.ShowHidden.Value))
                    owner.Adapter.Read(item, out isFavorite, out isHidden);
                Render();
            }
            catch (System.Exception ex) { Clear(); owner.WarnOnce(ex); }
        }

        private void Render()
        {
            if (owner == null) return;
            SetBadge(ref favorite, item != null && owner.ShowFavorites.Value && (isFavorite || hovered), false);
            SetBadge(ref hidden, item != null && owner.ShowHidden.Value && hovered, true);
        }

        public void OnPointerEnter(PointerEventData eventData) { hovered = true; Render(); }
        public void OnPointerExit(PointerEventData eventData) { hovered = false; Render(); }

        private void ToggleFavorite() { Toggle(false); }
        private void ToggleHidden() { Toggle(true); }
        private void Toggle(bool hide)
        {
            if (!hovered || item == null || owner == null) return;
            // The original operation can rebuild the list and rebind this cell.
            // Capture its current item before entering that operation.
            CustomSelectInfo clicked = item;
            try
            {
                if (hide) owner.Adapter.ToggleHidden(clicked);
                else owner.Adapter.ToggleFavorite(clicked);
                Refresh();
            }
            catch (System.Exception ex) { owner.WarnOnce(ex); }
        }

        private void SetBadge(ref BadgeGraphic graphic, bool visible, bool isHidden)
        {
            if (visible && graphic == null)
            {
                var badge = new GameObject(isHidden ? "FavorHide_HiddenBadge" : "FavorHide_FavoriteBadge",
                    typeof(RectTransform), typeof(CanvasRenderer), typeof(LayoutElement));
                badge.transform.SetParent(transform, false);
                badge.GetComponent<LayoutElement>().ignoreLayout = true;
                graphic = badge.AddComponent<BadgeGraphic>();
                graphic.Hidden = isHidden;
                graphic.Clicked = isHidden ? (System.Action)ToggleHidden : ToggleFavorite;
                graphic.maskable = true;
            }
            if (graphic == null) return;
            graphic.SetFilled(isFavorite);
            graphic.SetHiddenState(this.isHidden);
            graphic.SetInteractive(visible && hovered);
            RectTransform rect = graphic.rectTransform;
            rect.anchorMin = rect.anchorMax = rect.pivot = new Vector2(1, isHidden ? 0 : 1);
            rect.anchoredPosition = new Vector2(-2, isHidden ? 2 : -2);
            float size = owner.BadgeSize.Value;
            rect.sizeDelta = new Vector2(size, size);
            rect.SetAsLastSibling();
            if (graphic.gameObject.activeSelf != visible) graphic.gameObject.SetActive(visible);
        }

        internal void Clear()
        {
            item = null;
            isFavorite = isHidden = false;
            if (thumbnail != null) thumbnail.raycastTarget = originalRaycastTarget;
            if (favorite != null) { favorite.CancelPress(); favorite.gameObject.SetActive(false); }
            if (hidden != null) { hidden.CancelPress(); hidden.gameObject.SetActive(false); }
        }

        private void OnEnable() { Refresh(); }
        private void OnDisable()
        {
            hovered = false;
            if (favorite != null) favorite.CancelPress();
            if (hidden != null) hidden.CancelPress();
            Render();
        }
        private void OnDestroy()
        {
            if (owner != null) owner.Unregister(this);
            if (thumbnail != null) thumbnail.raycastTarget = originalRaycastTarget;
            if (favorite != null) Destroy(favorite.gameObject);
            if (hidden != null) Destroy(hidden.gameObject);
        }
    }
}
