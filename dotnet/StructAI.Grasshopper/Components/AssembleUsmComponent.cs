using System.Drawing;
using System.Text;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using Rhino;
using StructAI.Core;
using StructAI.Grasshopper.Types;
using StructAI.Rhino;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component assembling StructAI element payloads into a validated USM model.
/// </summary>
public sealed class AssembleUsmComponent : GH_Component
{
    public AssembleUsmComponent()
        : base(
            "StructAI Assemble USM",
            "Assemble",
            "Assemble StructAI element payloads into a validated Unified Structural Model (USM)",
            "StructAI",
            "3. Model & Solve")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B301");

    protected override Bitmap Icon => IconFactory.Create("USM", Color.FromArgb(40, 80, 165));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddGenericParameter("Elements", "Elements", "StructAI element and metadata payloads", GH_ParamAccess.list);
        pManager.AddTextParameter("Project", "Project", "Project name (GH_Model uses metadata str.project if present)", GH_ParamAccess.item, "GH_Model");
        pManager.AddNumberParameter("Tolerance", "Tolerance", "Node merge tolerance in meters", GH_ParamAccess.item, 0.001);
        pManager.AddBooleanParameter("SplitIntersections", "SplitIntersections", "Split crossing line members at intersections", GH_ParamAccess.item, false);
        pManager.AddBooleanParameter("AutoCombos", "AutoCombos", "Auto-generate GB 50009 load combinations", GH_ParamAccess.item, true);
        pManager.AddTextParameter("OutputPath", "OutputPath", "Optional file path to save the assembled USM JSON", GH_ParamAccess.item, "");
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddGenericParameter("USM", "USM", "Assembled and validated USM model", GH_ParamAccess.item);
        pManager.AddTextParameter("Json", "Json", "Serialized USM JSON", GH_ParamAccess.item);
        pManager.AddTextParameter("OutputPath", "OutputPath", "Resolved saved USM file path (if OutputPath was specified)", GH_ParamAccess.item);
        pManager.AddIntegerParameter("Nodes", "Nodes", "Total node count", GH_ParamAccess.item);
        pManager.AddIntegerParameter("Members", "Members", "Total member count", GH_ParamAccess.item);
        pManager.AddIntegerParameter("Areas", "Areas", "Total area count", GH_ParamAccess.item);
        pManager.AddTextParameter("Report", "Report", "Assembly diagnostics report", GH_ParamAccess.item);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        var rawItems = new List<IGH_Goo>();
        if (!DA.GetDataList(0, rawItems) || rawItems.Count == 0)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "No StructAI elements provided.");
            return;
        }

        string project = "GH_Model";
        double tolerance = 0.001;
        bool splitIntersections = false;
        bool autoCombos = true;
        string outputPath = string.Empty;

        DA.GetData(1, ref project);
        DA.GetData(2, ref tolerance);
        DA.GetData(3, ref splitIntersections);
        DA.GetData(4, ref autoCombos);
        DA.GetData(5, ref outputPath);

        var lines = new List<RawLineElement>();
        var areas = new List<RawAreaElement>();
        var points = new List<RawPointElement>();
        var docMeta = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        foreach (IGH_Goo item in rawItems)
        {
            StructAIElementPayload? payload = UnwrapPayload(item);
            if (payload == null)
            {
                continue;
            }

            if (payload.Metadata != null)
            {
                foreach (var kv in payload.Metadata)
                {
                    if (!string.IsNullOrWhiteSpace(kv.Key) && kv.Value != null)
                    {
                        docMeta[kv.Key] = kv.Value;
                    }
                }
            }
            if (payload.Line != null)
            {
                lines.Add(payload.Line);
            }
            if (payload.Area != null)
            {
                areas.Add(payload.Area);
            }
            if (payload.Point != null)
            {
                points.Add(payload.Point);
            }
        }

        double unitScale = docMeta.TryGetValue("str.units_already_meters", out string? flag)
            && string.Equals(flag.Trim(), "true", StringComparison.OrdinalIgnoreCase)
            ? 1.0
            : RhinoUnitHelper.GetScaleToMeters(RhinoDoc.ActiveDoc?.ModelUnitSystem ?? UnitSystem.Meters);

        string trimmedProject = string.IsNullOrWhiteSpace(project) ? "GH_Model" : project.Trim();
        string effectiveProject = trimmedProject == "GH_Model"
            && docMeta.TryGetValue("str.project", out string? metaProject)
            && !string.IsNullOrWhiteSpace(metaProject)
            ? metaProject.Trim()
            : trimmedProject;

        TopologyBuildResult result;
        try
        {
            var options = new TopologyBuildOptions
            {
                ProjectName = effectiveProject,
                Source = "grasshopper",
                CreatedBy = "StructAI.Grasshopper",
                NodeMergeToleranceM = tolerance > 0.0 ? tolerance : 1.0e-3,
                SplitIntersections = splitIntersections,
                AutoGenerateGb50009Combos = autoCombos,
                UnitScaleToMeters = unitScale,
                DocumentMetadata = docMeta,
            };

            using var spatialIndex = new RhinoRTreeIndex();
            result = TopologyBuilder.Build(lines, areas, points, options, spatialIndex);
        }
        catch (Exception ex)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Error, ex.Message);
            return;
        }

        string json = UsmSerializer.Serialize(result.Model);
        string resolvedOutputPath = string.Empty;
        if (!string.IsNullOrWhiteSpace(outputPath))
        {
            resolvedOutputPath = Path.GetFullPath(outputPath.Trim());
            UsmSerializer.Save(result.Model, resolvedOutputPath);
        }

        string report = FormatReport(result, unitScale, resolvedOutputPath);
        foreach (string warning in result.Diagnostics.Warnings)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, warning);
        }

        DA.SetData(0, new StructAIModelGoo(result.Model));
        DA.SetData(1, json);
        DA.SetData(2, resolvedOutputPath);
        DA.SetData(3, result.Model.Nodes.Count);
        DA.SetData(4, result.Model.Members.Count);
        DA.SetData(5, result.Model.Areas.Count);
        DA.SetData(6, report);
    }

    private static StructAIElementPayload? UnwrapPayload(IGH_Goo? goo)
    {
        if (goo == null)
        {
            return null;
        }
        if (goo is StructAIElementGoo elemGoo)
        {
            return elemGoo.Value;
        }
        if (goo.CastTo(out StructAIElementPayload payload))
        {
            return payload;
        }
        return goo.ScriptVariable() as StructAIElementPayload;
    }

    private static string FormatReport(TopologyBuildResult result, double unitScale, string resolvedOutputPath)
    {
        var sb = new StringBuilder();
        UsmModel m = result.Model;
        TopologyDiagnostics d = result.Diagnostics;

        sb.AppendLine($"Project: {m.Meta.Project} (unit scale -> m: {unitScale:G6})");
        sb.AppendLine($"Model: {m.Nodes.Count} nodes, {m.Members.Count} members, {m.Areas.Count} areas");
        sb.AppendLine($"Materials: {m.Materials.Count}, Sections: {m.Sections.Count}, Patterns: {m.LoadPatterns.Count}, Combos: {m.Combinations.Count}");
        sb.AppendLine($"Input: {d.InputLineCount} lines, {d.InputAreaCount} areas, {d.InputPointCount} points");
        sb.AppendLine($"Topology: merged {d.MergedNodeCount} nodes, split {d.SplitMemberCount} members, skipped {d.SkippedZeroLengthMembers} zero-len / {d.SkippedDuplicateMembers} dup / {d.SkippedDegenerateAreas} degen-area");
        if (d.HangingNodeIds.Count > 0)
        {
            sb.AppendLine($"Hanging nodes ({d.HangingNodeIds.Count}): {string.Join(", ", d.HangingNodeIds)}");
        }
        if (!string.IsNullOrEmpty(resolvedOutputPath))
        {
            sb.AppendLine($"Saved: {resolvedOutputPath}");
        }
        if (d.Warnings.Count > 0)
        {
            sb.AppendLine($"Warnings ({d.Warnings.Count}):");
            foreach (string w in d.Warnings.Take(10))
            {
                sb.AppendLine($"  - {w}");
            }
        }
        return sb.ToString().TrimEnd();
    }
}
