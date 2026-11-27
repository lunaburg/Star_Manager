using System;
using System.IO;
using StarManager.Unity6Preview;

internal static class PreviewRequestChecks
{
    private static int count;

    private static void Reject(string label, Action action)
    {
        try { action(); }
        catch (ArgumentException) { count++; return; }
        throw new Exception("Expected output collision to be rejected: " + label);
    }

    public static int Main()
    {
        var root = Path.Combine(Path.GetTempPath(), "unity6-preview-path-check");
        var bundle = Path.Combine(root, "main.unity3d");
        var dependency = Path.Combine(root, "dependency.unity3d");
        var report = Path.Combine(root, "result.json");
        Reject("bundle as report", () => new PreviewRequest { bundlePath = bundle, reportPath = bundle }.ValidateOutputPaths());
        Reject("bundle as image", () => new PreviewRequest { bundlePath = bundle, screenshotPath = bundle }.ValidateOutputPaths());
        Reject("dependency as report", () => new PreviewRequest { bundlePath = bundle, dependencies = new[] { dependency }, reportPath = dependency }.ValidateOutputPaths());
        Reject("dependency as image", () => new PreviewRequest { dependencies = new[] { dependency }, screenshotPath = dependency }.ValidateOutputPaths());
        Reject("clothing compositor as image", () => new PreviewRequest
        {
            hs2 = new Hs2MaterialContext { clothesCompositorPath = dependency }, screenshotPath = dependency,
        }.ValidateOutputPaths());
        Reject("report as image", () => new PreviewRequest { reportPath = report, screenshotPath = report }.ValidateOutputPaths());
        Reject("case-insensitive alias", () => new PreviewRequest { bundlePath = bundle, reportPath = bundle.ToUpperInvariant() }.ValidateOutputPaths());
        Reject("dot-segment alias", () => new PreviewRequest { bundlePath = bundle, screenshotPath = Path.Combine(root, "sub", "..", "main.unity3d") }.ValidateOutputPaths());
        new PreviewRequest { bundlePath = bundle, dependencies = new[] { dependency }, reportPath = report, screenshotPath = Path.Combine(root, "preview.png") }.ValidateOutputPaths();
        count++;
        Console.WriteLine(count + " input/output path checks passed; no Unity runtime was executed.");
        return 0;
    }
}
