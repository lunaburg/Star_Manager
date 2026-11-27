using Mono.Cecil;

var gameDir = args[1];
var resolver = new DefaultAssemblyResolver();
resolver.AddSearchDirectory(Path.Combine(gameDir, "BepInEx", "core"));
resolver.AddSearchDirectory(Path.Combine(gameDir, "HoneySelect2_Data", "Managed"));
using var assembly = AssemblyDefinition.ReadAssembly(args[0], new ReaderParameters { AssemblyResolver = resolver });
if (args.Length >= 3 && args[2] == "hair-audit")
{
    foreach (var type in assembly.MainModule.Types.SelectMany(AllTypes))
    {
        foreach (var field in type.Fields.Where(f => f.HasConstant && f.Name.IndexOf("hair", StringComparison.OrdinalIgnoreCase) >= 0))
            Console.WriteLine("CATEGORY " + field.FullName + " = " + field.Constant);
        foreach (var field in type.Fields.Where(f => f.Name == "51D5A33982019B2B68A2A9A02F8B7E7BAEBEAEF7"))
            Console.WriteLine("HAIR CATEGORY ARRAY " + BitConverter.ToString(field.InitialValue));
        foreach (var method in type.Methods.Where(m => m.HasBody))
        {
            var hits = method.Body.Instructions.Where(i =>
                i.Operand?.ToString()?.Contains("CvsC_Clothes") == true ||
                type.FullName.Contains("CvsH_Hair") && (i.Operand?.ToString()?.Contains("CreateSelectList") == true ||
                i.Operand?.ToString()?.Contains("CustomSelectScrollController") == true)).ToArray();
            if (hits.Length == 0) continue;
            Console.WriteLine("AUDIT " + method.FullName);
            foreach (var instruction in hits) Console.WriteLine(instruction);
        }
    }
    return;
}
foreach (var type in assembly.MainModule.Types.Where(t =>
    t.FullName.StartsWith("HS2_FavorHide.") || t.FullName.Contains("CustomSelectScrollViewInfo") ||
    t.Namespace == "CharaCustom" && t.Name.Contains("Hair")))
{
    Console.WriteLine("TYPE " + type.FullName + " : " + type.BaseType);
    foreach (var attribute in type.CustomAttributes.Where(a => !a.AttributeType.FullName.StartsWith("System.")))
        Console.WriteLine("ATTRIBUTE " + attribute.AttributeType + " " + string.Join(" | ", attribute.ConstructorArguments.Select(a => a.Value)));
    foreach (var field in type.Fields.Where(_ => args.Length < 3))
        Console.WriteLine("FIELD " + field.FullName + (field.HasConstant ? " = " + field.Constant : ""));
    foreach (var method in type.Methods.Where(m => args.Length >= 3 ? args[2].Split(',').Contains(m.Name) : type.Name == "CustomSelectScrollViewInfo" || new[] {
        "IsTargetController", "EnsureSidebar", "IsPrimarySidebar", "OnListCreating", "OnListCreated", "OnSelectionChanged",
        "PollSelection", "NotifySelectionChanged", "CategoryBadge", "GetVisibleItems", "Awake", "HandleRightClick"
    }.Contains(m.Name)))
    {
        Console.WriteLine("METHOD " + method.FullName);
        if (method.HasBody) foreach (var instruction in method.Body.Instructions) Console.WriteLine("  " + instruction);
    }
    foreach (var nested in type.NestedTypes.Where(_ => args.Length < 3))
    {
        Console.WriteLine("NESTED " + nested.FullName);
        foreach (var field in nested.Fields) Console.WriteLine("FIELD " + field.FullName);
    }
}

static IEnumerable<TypeDefinition> AllTypes(TypeDefinition type)
{
    yield return type;
    foreach (var nested in type.NestedTypes)
        foreach (var item in AllTypes(nested)) yield return item;
}
