using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class SectionCatalogTests
{
    [Theory]
    [InlineData("COL_500x500", 0.50, 0.50, 0.25)]
    [InlineData("BEAM_300x600", 0.30, 0.60, 0.18)]
    [InlineData("RECT_400x700", 0.40, 0.70, 0.28)]
    [InlineData("0.3x0.6", 0.30, 0.60, 0.18)]
    public void ParseRectSections_ProducesMetersAndExactArea(
        string sectionId,
        double expectedB,
        double expectedH,
        double expectedAreaM2)
    {
        UsmSection sec = SectionCatalog.ParseSection(sectionId, "C30");
        Assert.Equal("rect", sec.Shape);
        Assert.Equal("C30", sec.MaterialId);
        Assert.Equal(expectedB, sec.Dims["b"], precision: 12);
        Assert.Equal(expectedH, sec.Dims["h"], precision: 12);
        Assert.Equal(expectedAreaM2, SectionCatalog.ComputeAreaM2(sec), precision: 12);
    }

    [Fact]
    public void ParseHSection_ProducesExactDimensionsAndArea()
    {
        UsmSection sec = SectionCatalog.ParseSection("H400x200x8x13", "Q355");
        Assert.Equal("i_section", sec.Shape);
        Assert.Equal("Q355", sec.MaterialId);
        Assert.Equal(0.400, sec.Dims["h"], precision: 12);
        Assert.Equal(0.200, sec.Dims["bf"], precision: 12);
        Assert.Equal(0.008, sec.Dims["tw"], precision: 12);
        Assert.Equal(0.013, sec.Dims["tf"], precision: 12);

        double expectedArea = 2.0 * (0.200 * 0.013) + (0.400 - 2.0 * 0.013) * 0.008;
        Assert.Equal(expectedArea, SectionCatalog.ComputeAreaM2(sec), precision: 12);
    }

    [Fact]
    public void ParsePipeSection_ProducesExactDimensionsAndArea()
    {
        UsmSection sec = SectionCatalog.ParseSection("P108x8", "Q355");
        Assert.Equal("pipe", sec.Shape);
        Assert.Equal(0.108, sec.Dims["od"], precision: 12);
        Assert.Equal(0.008, sec.Dims["tw"], precision: 12);

        double innerDiameter = 0.108 - 2.0 * 0.008;
        double expectedArea = Math.PI * 0.25 * (0.108 * 0.108 - innerDiameter * innerDiameter);
        Assert.Equal(expectedArea, SectionCatalog.ComputeAreaM2(sec), precision: 12);
    }

    [Fact]
    public void ParseBoxSections_ThreeAndFourParameters_ProduceExactDimensionsAndArea()
    {
        UsmSection sqBox = SectionCatalog.ParseSection("B400x400x16", "Q355");
        Assert.Equal("box", sqBox.Shape);
        Assert.Equal(0.400, sqBox.Dims["h"], precision: 12);
        Assert.Equal(0.400, sqBox.Dims["b"], precision: 12);
        Assert.Equal(0.016, sqBox.Dims["tf"], precision: 12);
        Assert.Equal(0.016, sqBox.Dims["tw"], precision: 12);
        double expectedSqArea = 0.400 * 0.400 - (0.400 - 0.032) * (0.400 - 0.032);
        Assert.Equal(expectedSqArea, SectionCatalog.ComputeAreaM2(sqBox), precision: 12);

        UsmSection rectBox = SectionCatalog.ParseSection("B400x300x12x16", "Q355");
        Assert.Equal("box", rectBox.Shape);
        Assert.Equal(0.400, rectBox.Dims["h"], precision: 12);
        Assert.Equal(0.300, rectBox.Dims["b"], precision: 12);
        Assert.Equal(0.012, rectBox.Dims["tw"], precision: 12);
        Assert.Equal(0.016, rectBox.Dims["tf"], precision: 12);
        double expectedRectArea = 0.400 * 0.300 - (0.300 - 0.024) * (0.400 - 0.032);
        Assert.Equal(expectedRectArea, SectionCatalog.ComputeAreaM2(rectBox), precision: 12);
    }

    [Theory]
    [InlineData("SLAB_120", "slab", 0.12)]
    [InlineData("WALL_250", "wall", 0.25)]
    [InlineData("SLAB_0.15", "slab", 0.15)]
    public void ParseSlabAndWallSections_ProducesExpectedThickness(
        string sectionId,
        string expectedShape,
        double expectedThicknessM)
    {
        UsmSection sec = SectionCatalog.ParseSection(sectionId, "C30");
        Assert.Equal(expectedShape, sec.Shape);
        Assert.Equal(expectedThicknessM, sec.Dims["thickness"], precision: 12);
        Assert.Equal(0.0, SectionCatalog.ComputeAreaM2(sec), precision: 12);
    }

    [Theory]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("UNKNOWN_SECTION")]
    [InlineData("ANGLE_100x100x10")]
    public void UnknownOrBlankSection_ThrowsOnParseAndReturnsFalseOnTryParse(string sectionId)
    {
        Assert.False(SectionCatalog.TryParseSection(sectionId, "C30", out UsmSection? parsed));
        Assert.Null(parsed);
        Assert.Throws<ArgumentException>(() => SectionCatalog.ParseSection(sectionId, "C30"));
    }

    [Fact]
    public void ComputeAreaM2_UnsupportedShape_ThrowsNotSupportedException()
    {
        var unsupported = new UsmSection
        {
            Id = "CUSTOM",
            Shape = "angle",
            MaterialId = "Q355",
        };
        Assert.Throws<NotSupportedException>(() => SectionCatalog.ComputeAreaM2(unsupported));
    }

    [Theory]
    [InlineData("column", "COL_500x500")]
    [InlineData("beam", "BEAM_300x600")]
    [InlineData("brace", "P108x8")]
    [InlineData("truss", "P108x8")]
    [InlineData("slab", "SLAB_120")]
    [InlineData("membrane", "SLAB_120")]
    [InlineData("wall", "WALL_250")]
    public void InferDefaultSectionId_ReturnsExpectedDefaults(string role, string expectedSectionId)
    {
        Assert.Equal(expectedSectionId, SectionCatalog.InferDefaultSectionId(role));
    }

    [Fact]
    public void InferMaterialFromSectionOrRole_HandlesExplicitHintsAndInferences()
    {
        UsmMaterial explicitConcrete = SectionCatalog.InferMaterialFromSectionOrRole("C40", "COL_500x500", "column");
        Assert.Equal("concrete", explicitConcrete.Type);
        Assert.Equal("C40", explicitConcrete.Grade);

        UsmMaterial explicitSteel = SectionCatalog.InferMaterialFromSectionOrRole("q235", "BEAM_300x600", "beam");
        Assert.Equal("steel", explicitSteel.Type);
        Assert.Equal("Q235", explicitSteel.Grade);

        UsmMaterial steelFromRole = SectionCatalog.InferMaterialFromSectionOrRole(null, "P108x8", "truss");
        Assert.Equal("steel", steelFromRole.Type);
        Assert.Equal("Q355", steelFromRole.Grade);

        UsmMaterial steelFromISection = SectionCatalog.InferMaterialFromSectionOrRole(null, "H400x200x8x13", "beam");
        Assert.Equal("steel", steelFromISection.Type);
        Assert.Equal("Q355", steelFromISection.Grade);

        UsmMaterial concreteFallback = SectionCatalog.InferMaterialFromSectionOrRole(null, "COL_500x500", "column");
        Assert.Equal("concrete", concreteFallback.Type);
        Assert.Equal("C30", concreteFallback.Grade);

        Assert.Throws<ArgumentException>(() =>
            SectionCatalog.InferMaterialFromSectionOrRole("TIMBER", "BEAM_300x600", "beam"));
    }
}
