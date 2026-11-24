using System.Drawing;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using Rhino;
using StructAI.Core;
using StructAI.Grasshopper.Types;
using StructAI.Rhino;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component baking a USM model into the active Rhino document and optionally saving a .3dm file.
/// </summary>
public sealed class BakeUsmComponent : GH_Component
{
    public BakeUsmComponent()
        : base(
            "StructAI Bake USM",
            "BakeUSM",
            "Bake a USM model into the active Rhino document with structural layers and str.* UserText",
            "StructAI",
            "3. Model & Solve")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B302");

    protected override Bitmap Icon => IconFactory.Create("BAK", Color.FromArgb(170, 95, 25));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddGenericParameter("USM", "USM", "StructAI USM model (StructAIModelGoo)", GH_ParamAccess.item);
        pManager.AddBooleanParameter("Bake", "Bake", "Set True to bake model into Rhino document", GH_ParamAccess.item, false);
        pManager.AddBooleanParameter("ClearExisting", "ClearExisting", "Clear existing objects and str.* doc strings before baking", GH_ParamAccess.item, false);
        pManager.AddTextParameter("Save3dmPath", "Save3dmPath", "Optional .3dm file path to save after baking", GH_ParamAccess.item, "");
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddBooleanParameter("Baked", "Baked", "True when model was baked into Rhino", GH_ParamAccess.item);
        pManager.AddTextParameter("Info", "Info", "Baking status and summary", GH_ParamAccess.item);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        IGH_Goo? rawUsm = null;
        bool bake = false;
        bool clearExisting = false;
        string save3dmPath = string.Empty;

        if (!DA.GetData(0, ref rawUsm) || rawUsm == null)
        {
            DA.SetData(0, false);
            DA.SetData(1, "No USM model provided.");
            return;
        }

        DA.GetData(1, ref bake);
        DA.GetData(2, ref clearExisting);
        DA.GetData(3, ref save3dmPath);

        if (!bake)
        {
            DA.SetData(0, false);
            DA.SetData(1, "Idle (set Bake=True to bake into Rhino)");
            return;
        }

        UsmModel? model = UnwrapModel(rawUsm);
        if (model == null)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Input USM must be a StructAI USM model.");
            DA.SetData(0, false);
            DA.SetData(1, "Invalid USM input.");
            return;
        }

        RhinoDoc? doc = RhinoDoc.ActiveDoc;
        if (doc == null)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "No active Rhino document.");
            DA.SetData(0, false);
            DA.SetData(1, "No active Rhino document.");
            return;
        }

        try
        {
            RhinoUsmImporter.BuildInDoc(doc, model, clearExisting);
            string info = $"Baked '{model.Meta.Project}' ({model.Nodes.Count}N/{model.Members.Count}M/{model.Areas.Count}A) into Rhino.";

            if (!string.IsNullOrWhiteSpace(save3dmPath))
            {
                string fullPath = Path.GetFullPath(save3dmPath.Trim());
                bool saved = RhinoUsmImporter.Save3dm(doc, fullPath);
                info += saved ? $" Saved .3dm -> {fullPath}" : $" Failed to save .3dm -> {fullPath}";
            }

            DA.SetData(0, true);
            DA.SetData(1, info);
        }
        catch (Exception ex)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Error, ex.Message);
            DA.SetData(0, false);
            DA.SetData(1, $"Bake error: {ex.Message}");
        }
    }

    private static UsmModel? UnwrapModel(IGH_Goo goo)
    {
        if (goo is StructAIModelGoo modelGoo)
        {
            return modelGoo.Value;
        }
        if (goo.CastTo(out UsmModel model))
        {
            return model;
        }
        return goo.ScriptVariable() as UsmModel;
    }
}
