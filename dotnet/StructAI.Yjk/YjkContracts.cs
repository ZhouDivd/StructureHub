using System.Text.Json.Serialization;

namespace StructAI.Yjk;

public sealed class YdbExportOptions
{
    public double DefaultStoryHeightM { get; set; } = 3.6;
    public double ElevationToleranceM { get; set; } = 0.05;
    public bool WriteMaterialProperties { get; set; } = true;
    public bool WriteLoads { get; set; } = true;
    public string? MappingOutputPath { get; set; }
    public YjkPreprocessParams? PreprocessParams { get; set; }
}

public sealed class YdbExportReport
{
    [JsonPropertyName("ok")]
    public bool Ok { get; set; } = true;

    [JsonPropertyName("input_usm")]
    public string? InputUsm { get; set; }

    [JsonPropertyName("output_ydb")]
    public string OutputYdb { get; set; } = string.Empty;

    [JsonPropertyName("mapping_path")]
    public string? MappingPath { get; set; }

    [JsonPropertyName("story_count")]
    public int StoryCount { get; set; }

    [JsonPropertyName("joint_count")]
    public int JointCount { get; set; }

    [JsonPropertyName("column_count")]
    public int ColumnCount { get; set; }

    [JsonPropertyName("beam_count")]
    public int BeamCount { get; set; }

    [JsonPropertyName("brace_count")]
    public int BraceCount { get; set; }

    [JsonPropertyName("wall_count")]
    public int WallCount { get; set; }

    [JsonPropertyName("slab_count")]
    public int SlabCount { get; set; }

    [JsonPropertyName("section_count")]
    public int SectionCount { get; set; }

    [JsonPropertyName("release_count")]
    public int ReleaseCount { get; set; }

    [JsonPropertyName("load_count")]
    public int LoadCount { get; set; }

    [JsonPropertyName("concrete_unit_weight_kn_m3")]
    public double ConcreteUnitWeightKnM3 { get; set; }

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; set; } = new();
}

public sealed class YjkStoryMapEntry
{
    [JsonPropertyName("story_no")]
    public int StoryNo { get; set; }

    [JsonPropertyName("std_flr_id")]
    public int StdFlrId { get; set; }

    [JsonPropertyName("floor_id")]
    public int FloorId { get; set; }

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("bot_m")]
    public double BotM { get; set; }

    [JsonPropertyName("top_m")]
    public double TopM { get; set; }
}

public sealed class YjkNodeMapEntry
{
    [JsonPropertyName("usm_id")]
    public string UsmId { get; set; } = string.Empty;

    [JsonPropertyName("ydb_id")]
    public int YdbId { get; set; }

    [JsonPropertyName("ydb_no")]
    public int YdbNo { get; set; }

    [JsonPropertyName("story_no")]
    public int StoryNo { get; set; }

    [JsonPropertyName("story_joint_no")]
    public int StoryJointNo { get; set; }

    [JsonPropertyName("xyz")]
    public double[] Xyz { get; set; } = new double[3];
}

public sealed class YjkMemberMapEntry
{
    [JsonPropertyName("usm_id")]
    public string UsmId { get; set; } = string.Empty;

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = string.Empty;

    [JsonPropertyName("ydb_id")]
    public int YdbId { get; set; }

    [JsonPropertyName("ydb_no")]
    public int YdbNo { get; set; }

    [JsonPropertyName("story_no")]
    public int StoryNo { get; set; }

    [JsonPropertyName("story_elem_no")]
    public int StoryElemNo { get; set; }

    [JsonPropertyName("i_node")]
    public string INode { get; set; } = string.Empty;

    [JsonPropertyName("j_node")]
    public string JNode { get; set; } = string.Empty;

    [JsonPropertyName("start_xyz")]
    public double[] StartXyz { get; set; } = new double[3];

    [JsonPropertyName("end_xyz")]
    public double[] EndXyz { get; set; } = new double[3];

    [JsonPropertyName("length_m")]
    public double LengthM { get; set; }
}

public sealed class YjkAreaMapEntry
{
    [JsonPropertyName("usm_id")]
    public string UsmId { get; set; } = string.Empty;

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = string.Empty;

    [JsonPropertyName("ydb_id")]
    public int YdbId { get; set; }

    [JsonPropertyName("ydb_no")]
    public int YdbNo { get; set; }

    [JsonPropertyName("story_no")]
    public int StoryNo { get; set; }
}

public sealed class YjkExportMapping
{
    [JsonPropertyName("project")]
    public string Project { get; set; } = string.Empty;

    [JsonPropertyName("has_story_concept")]
    public bool HasStoryConcept { get; set; } = true;

    [JsonPropertyName("stories")]
    public List<YjkStoryMapEntry> Stories { get; set; } = new();

    [JsonPropertyName("nodes")]
    public Dictionary<string, YjkNodeMapEntry> Nodes { get; set; } = new(StringComparer.Ordinal);

    [JsonPropertyName("members")]
    public Dictionary<string, YjkMemberMapEntry> Members { get; set; } = new(StringComparer.Ordinal);

    [JsonPropertyName("areas")]
    public Dictionary<string, YjkAreaMapEntry> Areas { get; set; } = new(StringComparer.Ordinal);
}
