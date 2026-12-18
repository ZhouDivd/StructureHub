using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace StructAI.Core;

public sealed class UsmMeta
{
    [JsonPropertyName("usm_version")]
    public string UsmVersion { get; set; } = "0.1";

    [JsonPropertyName("project")]
    public string Project { get; set; } = string.Empty;

    [JsonPropertyName("units")]
    public string Units { get; set; } = "kN_m_C";

    [JsonPropertyName("source")]
    public string Source { get; set; } = "structai";

    [JsonPropertyName("created_by")]
    public string CreatedBy { get; set; } = "structai-hub";
}

public sealed class UsmMaterial
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("type")]
    public string Type { get; set; } = "concrete";

    [JsonPropertyName("grade")]
    public string Grade { get; set; } = string.Empty;

    [JsonPropertyName("e")]
    public double E { get; set; }

    [JsonPropertyName("nu")]
    public double Nu { get; set; }

    [JsonPropertyName("density")]
    public double Density { get; set; }

    [JsonPropertyName("fy")]
    public double? Fy { get; set; }

    [JsonPropertyName("fc")]
    public double? Fc { get; set; }
}

public sealed class UsmSection
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("shape")]
    public string Shape { get; set; } = "rect";

    [JsonPropertyName("dims")]
    public Dictionary<string, double> Dims { get; set; } = new();

    [JsonPropertyName("material_id")]
    public string MaterialId { get; set; } = string.Empty;
}

public sealed class UsmNode
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("xyz")]
    public double[] Xyz { get; set; } = new double[3];

    [JsonPropertyName("restraint")]
    public bool[] Restraint { get; set; } = new bool[6];

    [JsonPropertyName("tags")]
    public List<string> Tags { get; set; } = new();
}

public sealed class LocalAxes
{
    [JsonPropertyName("e1")]
    public double[] E1 { get; set; } = new double[3];

    [JsonPropertyName("e2")]
    public double[] E2 { get; set; } = new double[3];

    [JsonPropertyName("e3")]
    public double[] E3 { get; set; } = new double[3];
}

public sealed class UsmMember
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("i_node")]
    public string INode { get; set; } = string.Empty;

    [JsonPropertyName("j_node")]
    public string JNode { get; set; } = string.Empty;

    [JsonPropertyName("section_id")]
    public string SectionId { get; set; } = string.Empty;

    [JsonPropertyName("role")]
    public string Role { get; set; } = "beam";

    [JsonPropertyName("local_axes")]
    public LocalAxes LocalAxes { get; set; } = new();

    [JsonPropertyName("beta")]
    public double Beta { get; set; }

    [JsonPropertyName("releases_i")]
    public bool[] ReleasesI { get; set; } = new bool[6];

    [JsonPropertyName("releases_j")]
    public bool[] ReleasesJ { get; set; } = new bool[6];

    [JsonPropertyName("cardinal_point")]
    public int CardinalPoint { get; set; } = 10;

    [JsonPropertyName("offset_local")]
    public double[] OffsetLocal { get; set; } = new double[3];

    [JsonPropertyName("group")]
    public string? Group { get; set; }
}

public sealed class UsmArea
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("node_ids")]
    public List<string> NodeIds { get; set; } = new();

    [JsonPropertyName("type")]
    public string Type { get; set; } = "slab";

    [JsonPropertyName("thickness")]
    public double Thickness { get; set; }

    [JsonPropertyName("material_id")]
    public string MaterialId { get; set; } = string.Empty;

    [JsonPropertyName("section_id")]
    public string? SectionId { get; set; }
}

public sealed class UsmLoadPattern
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("type")]
    public string Type { get; set; } = "dead";

    [JsonPropertyName("self_weight_factor")]
    public double SelfWeightFactor { get; set; }
}

public sealed class PointLoad
{
    [JsonPropertyName("node_id")]
    public string NodeId { get; set; } = string.Empty;

    [JsonPropertyName("pattern")]
    public string Pattern { get; set; } = string.Empty;

    [JsonPropertyName("forces")]
    public double[] Forces { get; set; } = new double[6];
}

public sealed class LineLoad
{
    [JsonPropertyName("member_id")]
    public string MemberId { get; set; } = string.Empty;

    [JsonPropertyName("pattern")]
    public string Pattern { get; set; } = string.Empty;

    [JsonPropertyName("direction")]
    public string Direction { get; set; } = "gravity";

    [JsonPropertyName("val_i")]
    public double ValI { get; set; }

    [JsonPropertyName("val_j")]
    public double ValJ { get; set; }

    [JsonPropertyName("dist_i")]
    public double DistI { get; set; }

    [JsonPropertyName("dist_j")]
    public double DistJ { get; set; } = 1.0;

    [JsonPropertyName("source_tag")]
    public string SourceTag { get; set; } = string.Empty;
}

public sealed class SlabLineLoad
{
    [JsonPropertyName("area_id")]
    public string AreaId { get; set; } = string.Empty;

    [JsonPropertyName("pattern")]
    public string Pattern { get; set; } = string.Empty;

    [JsonPropertyName("direction")]
    public string Direction { get; set; } = "gravity";

    [JsonPropertyName("p1")]
    public double[] P1 { get; set; } = new double[2];

    [JsonPropertyName("p2")]
    public double[] P2 { get; set; } = new double[2];

    [JsonPropertyName("val_i")]
    public double ValI { get; set; }

    [JsonPropertyName("val_j")]
    public double ValJ { get; set; }

    [JsonPropertyName("width")]
    public double Width { get; set; } = 0.2;

    [JsonPropertyName("source_tag")]
    public string SourceTag { get; set; } = string.Empty;
}

public sealed class AreaLoad
{
    [JsonPropertyName("area_id")]
    public string AreaId { get; set; } = string.Empty;

    [JsonPropertyName("pattern")]
    public string Pattern { get; set; } = string.Empty;

    [JsonPropertyName("direction")]
    public string Direction { get; set; } = "gravity";

    [JsonPropertyName("value")]
    public double Value { get; set; }
}

public sealed class TemperatureLoad
{
    [JsonPropertyName("target_type")]
    public string TargetType { get; set; } = "member";

    [JsonPropertyName("target_id")]
    public string TargetId { get; set; } = string.Empty;

    [JsonPropertyName("pattern")]
    public string Pattern { get; set; } = string.Empty;

    [JsonPropertyName("delta_t_c")]
    public double DeltaTC { get; set; }

    [JsonPropertyName("load_type")]
    public string LoadType { get; set; } = "uniform";
}

public sealed class UsmLoads
{
    [JsonPropertyName("point")]
    public List<PointLoad> Point { get; set; } = new();

    [JsonPropertyName("line")]
    public List<LineLoad> Line { get; set; } = new();

    [JsonPropertyName("area")]
    public List<AreaLoad> Area { get; set; } = new();

    [JsonPropertyName("slab_line")]
    public List<SlabLineLoad> SlabLine { get; set; } = new();

    [JsonPropertyName("temperature")]
    public List<TemperatureLoad> Temperature { get; set; } = new();
}

public sealed class UsmCombination
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("factors")]
    public Dictionary<string, double> Factors { get; set; } = new();

    [JsonPropertyName("code")]
    public string? Code { get; set; }

    [JsonPropertyName("is_envelope")]
    public bool IsEnvelope { get; set; }
}

public sealed class ModalResult
{
    [JsonPropertyName("mode")]
    public int Mode { get; set; }

    [JsonPropertyName("period_s")]
    public double PeriodS { get; set; }

    [JsonPropertyName("frequency_hz")]
    public double FrequencyHz { get; set; }
}

public sealed class ReactionResult
{
    [JsonPropertyName("fx")]
    public double Fx { get; set; }

    [JsonPropertyName("fy")]
    public double Fy { get; set; }

    [JsonPropertyName("fz")]
    public double Fz { get; set; }

    [JsonPropertyName("mx")]
    public double Mx { get; set; }

    [JsonPropertyName("my")]
    public double My { get; set; }

    [JsonPropertyName("mz")]
    public double Mz { get; set; }
}

public sealed class DisplacementResult
{
    [JsonPropertyName("u1")]
    public double U1 { get; set; }

    [JsonPropertyName("u2")]
    public double U2 { get; set; }

    [JsonPropertyName("u3")]
    public double U3 { get; set; }

    [JsonPropertyName("r1")]
    public double R1 { get; set; }

    [JsonPropertyName("r2")]
    public double R2 { get; set; }

    [JsonPropertyName("r3")]
    public double R3 { get; set; }
}

public sealed class MemberForceResult
{
    [JsonPropertyName("stations")]
    public List<double> Stations { get; set; } = new();

    [JsonPropertyName("p")]
    public List<double> P { get; set; } = new();

    [JsonPropertyName("v2")]
    public List<double> V2 { get; set; } = new();

    [JsonPropertyName("v3")]
    public List<double> V3 { get; set; } = new();

    [JsonPropertyName("t")]
    public List<double> T { get; set; } = new();

    [JsonPropertyName("m2")]
    public List<double> M2 { get; set; } = new();

    [JsonPropertyName("m3")]
    public List<double> M3 { get; set; } = new();
}

public sealed class StoryDriftResult
{
    [JsonPropertyName("story")]
    public string Story { get; set; } = string.Empty;

    [JsonPropertyName("direction")]
    public string Direction { get; set; } = string.Empty;

    [JsonPropertyName("drift")]
    public double Drift { get; set; }

    [JsonPropertyName("label")]
    public string Label { get; set; } = string.Empty;

    [JsonPropertyName("x")]
    public double X { get; set; }

    [JsonPropertyName("y")]
    public double Y { get; set; }

    [JsonPropertyName("z")]
    public double Z { get; set; }
}

public sealed class BucklingResult
{
    [JsonPropertyName("case_name")]
    public string CaseName { get; set; } = string.Empty;

    [JsonPropertyName("mode")]
    public int Mode { get; set; } = 1;

    [JsonPropertyName("factor")]
    public double Factor { get; set; }
}

public sealed class SteelDesignResult
{
    [JsonPropertyName("design_section")]
    public string DesignSection { get; set; } = string.Empty;

    [JsonPropertyName("status")]
    public string Status { get; set; } = string.Empty;

    [JsonPropertyName("pmm_combo")]
    public string PmmCombo { get; set; } = string.Empty;

    [JsonPropertyName("pmm_ratio")]
    public double PmmRatio { get; set; }

    [JsonPropertyName("p_ratio")]
    public double PRatio { get; set; }

    [JsonPropertyName("m_maj_ratio")]
    public double MMajRatio { get; set; }

    [JsonPropertyName("m_min_ratio")]
    public double MMinRatio { get; set; }

    [JsonPropertyName("v_maj_combo")]
    public string VMajCombo { get; set; } = string.Empty;

    [JsonPropertyName("v_maj_ratio")]
    public double VMajRatio { get; set; }

    [JsonPropertyName("v_min_combo")]
    public string VMinCombo { get; set; } = string.Empty;

    [JsonPropertyName("v_min_ratio")]
    public double VMinRatio { get; set; }
}

public sealed class ConcreteDesignResult
{
    [JsonPropertyName("role")]
    public string Role { get; set; } = string.Empty;

    [JsonPropertyName("governing_combo")]
    public string GoverningCombo { get; set; } = string.Empty;

    [JsonPropertyName("as_top_cm2")]
    public double AsTopCm2 { get; set; }

    [JsonPropertyName("as_bot_cm2")]
    public double AsBotCm2 { get; set; }

    [JsonPropertyName("as_col_cm2")]
    public double AsColCm2 { get; set; }

    [JsonPropertyName("pmm_ratio")]
    public double PmmRatio { get; set; }

    [JsonPropertyName("av_maj_cm2_per_m")]
    public double AvMajCm2PerM { get; set; }

    [JsonPropertyName("error_summary")]
    public string ErrorSummary { get; set; } = string.Empty;

    [JsonPropertyName("warning_summary")]
    public string WarningSummary { get; set; } = string.Empty;
}

public sealed class AnalysisOptions
{
    [JsonPropertyName("p_delta")]
    public bool PDelta { get; set; }

    [JsonPropertyName("p_delta_factors")]
    public Dictionary<string, double> PDeltaFactors { get; set; } = new()
    {
        ["DEAD"] = 1.2,
        ["LIVE"] = 0.5,
    };

    [JsonPropertyName("p_delta_large_disp")]
    public bool PDeltaLargeDisp { get; set; }

    [JsonPropertyName("buckling")]
    public bool Buckling { get; set; }

    [JsonPropertyName("buckling_modes")]
    public int BucklingModes { get; set; } = 6;

    [JsonPropertyName("buckling_factors")]
    public Dictionary<string, double> BucklingFactors { get; set; } = new()
    {
        ["DEAD"] = 1.0,
        ["LIVE"] = 1.0,
    };

    [JsonPropertyName("run_steel_design")]
    public bool RunSteelDesign { get; set; }

    [JsonPropertyName("steel_design_code")]
    public string SteelDesignCode { get; set; } = string.Empty;

    [JsonPropertyName("run_concrete_design")]
    public bool RunConcreteDesign { get; set; }

    [JsonPropertyName("concrete_design_code")]
    public string ConcreteDesignCode { get; set; } = string.Empty;
}

public sealed class UsmResults
{
    [JsonPropertyName("modal")]
    public List<ModalResult> Modal { get; set; } = new();

    [JsonPropertyName("base_reactions")]
    public Dictionary<string, ReactionResult> BaseReactions { get; set; } = new();

    [JsonPropertyName("node_displacements")]
    public Dictionary<string, Dictionary<string, DisplacementResult>> NodeDisplacements { get; set; } = new();

    [JsonPropertyName("member_forces")]
    public Dictionary<string, Dictionary<string, MemberForceResult>> MemberForces { get; set; } = new();

    [JsonPropertyName("story_drifts")]
    public Dictionary<string, List<StoryDriftResult>> StoryDrifts { get; set; } = new();

    [JsonPropertyName("buckling")]
    public List<BucklingResult> Buckling { get; set; } = new();

    [JsonPropertyName("steel_design")]
    public Dictionary<string, SteelDesignResult> SteelDesign { get; set; } = new();

    [JsonPropertyName("concrete_design")]
    public Dictionary<string, ConcreteDesignResult> ConcreteDesign { get; set; } = new();
}

public sealed class UsmSceneAsset
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("source_format")]
    public string SourceFormat { get; set; } = "glb";

    [JsonPropertyName("asset_path")]
    public string AssetPath { get; set; } = string.Empty;

    [JsonPropertyName("category")]
    public string Category { get; set; } = "facade";

    [JsonPropertyName("offset_xyz")]
    public double[] OffsetXyz { get; set; } = new double[3];

    [JsonPropertyName("rotation_z_deg")]
    public double RotationZDeg { get; set; }

    [JsonPropertyName("scale")]
    public double Scale { get; set; } = 1.0;

    [JsonPropertyName("opacity")]
    public double Opacity { get; set; } = 1.0;

    [JsonPropertyName("visible")]
    public bool Visible { get; set; } = true;

    [JsonPropertyName("collision")]
    public string Collision { get; set; } = "none";

    [JsonPropertyName("triangle_count")]
    public int TriangleCount { get; set; }

    [JsonPropertyName("bounds_m")]
    public List<double>? BoundsM { get; set; }
}

public sealed class UsmStory
{
    [JsonPropertyName("no")]
    public int No { get; set; } = 1;

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("std_floor_no")]
    public int StdFlrNo { get; set; } = 1;

    [JsonPropertyName("bottom_z")]
    public double BottomZ { get; set; }

    [JsonPropertyName("height")]
    public double Height { get; set; } = 3.6;

    [JsonPropertyName("is_basement")]
    public bool IsBasement { get; set; }

    [JsonIgnore]
    public double TopZ => BottomZ + Height;
}

public sealed class UsmModel
{
    [JsonPropertyName("meta")]
    public UsmMeta Meta { get; set; } = new();

    [JsonPropertyName("materials")]
    public List<UsmMaterial> Materials { get; set; } = new();

    [JsonPropertyName("sections")]
    public List<UsmSection> Sections { get; set; } = new();

    [JsonPropertyName("nodes")]
    public List<UsmNode> Nodes { get; set; } = new();

    [JsonPropertyName("members")]
    public List<UsmMember> Members { get; set; } = new();

    [JsonPropertyName("areas")]
    public List<UsmArea> Areas { get; set; } = new();

    [JsonPropertyName("load_patterns")]
    public List<UsmLoadPattern> LoadPatterns { get; set; } = new();

    [JsonPropertyName("loads")]
    public UsmLoads Loads { get; set; } = new();

    [JsonPropertyName("combinations")]
    public List<UsmCombination> Combinations { get; set; } = new();

    [JsonPropertyName("analysis_options")]
    public AnalysisOptions? AnalysisOptions { get; set; }

    [JsonPropertyName("results")]
    public UsmResults? Results { get; set; }

    [JsonPropertyName("scene_assets")]
    public List<UsmSceneAsset> SceneAssets { get; set; } = new();

    [JsonPropertyName("stories")]
    public List<UsmStory> Stories { get; set; } = new();
}

public static class UsmSerializer
{
    private static readonly JsonSerializerOptions Options = new()
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    public static string Serialize(UsmModel model) => JsonSerializer.Serialize(model, Options);

    public static UsmModel Deserialize(string json)
    {
        return JsonSerializer.Deserialize<UsmModel>(json, Options)
            ?? throw new InvalidDataException("Failed to deserialize USM JSON into UsmModel.");
    }

    public static void Save(UsmModel model, string path)
    {
        string fullPath = Path.GetFullPath(path);
        string? dir = Path.GetDirectoryName(fullPath);
        if (!string.IsNullOrEmpty(dir))
        {
            Directory.CreateDirectory(dir);
        }
        File.WriteAllText(fullPath, Serialize(model));
    }

    public static UsmModel Load(string path)
    {
        string json = File.ReadAllText(path);
        return Deserialize(json);
    }
}
