using System;
using System.Reflection;
using CharaCustom;

namespace FavorHide.Badges
{
    // Bind once to the original plugin's identity and query methods. No XML copy,
    // local-slot guesses, or duplicate favorite/hidden state is kept here.
    internal sealed class FavorHideAdapter
    {
        private delegate void ResolveIdentity(CustomSelectInfo info, out string guid, out int category, out int slot);
        private readonly ResolveIdentity resolve;
        private readonly Func<string, int, int, bool> favorite;
        private readonly Func<string, int, int, bool> hidden;
        internal readonly Action<CustomSelectInfo> ToggleFavorite;
        internal readonly Action<CustomSelectInfo> ToggleHidden;
        internal readonly MethodInfo SaveFavorites;
        internal readonly MethodInfo SaveHidden;
        internal readonly MethodInfo IsTargetController;

        internal FavorHideAdapter(Assembly assembly)
        {
            Type core = assembly.GetType("HS2_FavorHide.FavorHideCore", true);
            Type hooks = assembly.GetType("HS2_FavorHide.FavorHideHooks", true);
            IsTargetController = Required(hooks, "IsTargetController", typeof(bool), typeof(CustomSelectScrollController));
            resolve = (ResolveIdentity)Delegate.CreateDelegate(typeof(ResolveIdentity), Required(core, "GetItemIdentity",
                typeof(void), typeof(CustomSelectInfo), typeof(string).MakeByRefType(), typeof(int).MakeByRefType(), typeof(int).MakeByRefType()));
            favorite = (Func<string, int, int, bool>)Delegate.CreateDelegate(typeof(Func<string, int, int, bool>),
                Required(core, "IsFavorited", typeof(bool), typeof(string), typeof(int), typeof(int)));
            hidden = (Func<string, int, int, bool>)Delegate.CreateDelegate(typeof(Func<string, int, int, bool>),
                Required(core, "IsHidden", typeof(bool), typeof(string), typeof(int), typeof(int)));
            SaveFavorites = Required(core, "SaveFavorites", typeof(void));
            SaveHidden = Required(core, "SaveHidden", typeof(void));
            ToggleFavorite = (Action<CustomSelectInfo>)Delegate.CreateDelegate(typeof(Action<CustomSelectInfo>),
                Required(core, "ToggleFavorite", typeof(void), typeof(CustomSelectInfo)));
            ToggleHidden = (Action<CustomSelectInfo>)Delegate.CreateDelegate(typeof(Action<CustomSelectInfo>),
                Required(core, "ToggleHidden", typeof(void), typeof(CustomSelectInfo)));
        }

        internal void Read(CustomSelectInfo info, out bool isFavorite, out bool isHidden)
        {
            isFavorite = isHidden = false;
            if (info == null) return;
            resolve(info, out string guid, out int category, out int slot);
            isFavorite = favorite(guid, category, slot);
            isHidden = hidden(guid, category, slot);
        }

        private static MethodInfo Required(Type type, string name, Type result, params Type[] parameters)
        {
            MethodInfo method = type.GetMethod(name, BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic,
                null, parameters, null);
            if (method == null || method.ReturnType != result) throw new MissingMethodException(type.FullName, name);
            return method;
        }
    }
}
