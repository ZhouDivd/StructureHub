using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class ValidatorTests
{
    private static UsmModel CreateMinimalValidModel()
    {
        var p1 = new[] { 0.0, 0.0, 0.0 };
        var p2 = new[] { 0.0, 0.0, 3.0 };
        return new UsmModel
        {
            Meta = new UsmMeta { Project = "Minimal" },
            Materials = { GbLibrary.Concrete("C30") },
            Sections =
            {
                new UsmSection
                {
                    Id = "COL",
                    Shape = "rect",
                    Dims = new Dictionary<string, double> { ["h"] = 0.4, ["b"] = 0.4 },
                    MaterialId = "C30",
                },
            },
            Nodes =
            {
                new UsmNode { Id = "N1", Xyz = p1, Restraint = new[] { true, true, true, true, true, true } },
                new UsmNode { Id = "N2", Xyz = p2 },
            },
            Members =
            {
                new UsmMember
                {
                    Id = "M1",
                    INode = "N1",
                    JNode = "N2",
                    SectionId = "COL",
                    Role = "column",
                    LocalAxes = LocalAxesCalculator.ComputeCsiAxes(p1, p2),
                },
            },
            LoadPatterns = { new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 } },
        };
    }

    [Fact]
    public void ValidMinimalModelProducesNoErrors()
    {
        var m = CreateMinimalValidModel();
        Assert.Empty(UsmValidator.Validate(m));
    }

    [Fact]
    public void DuplicateNodeIdIsRejected()
    {
        var m = CreateMinimalValidModel();
        m.Nodes.Add(new UsmNode { Id = "N1", Xyz = new[] { 1.0, 0.0, 0.0 } });
        var errs = UsmValidator.Validate(m);
        Assert.Contains(errs, e => e.Contains("Duplicate node id: N1"));
    }

    [Fact]
    public void UnknownSectionReferenceIsRejected()
    {
        var m = CreateMinimalValidModel();
        m.Members[0].SectionId = "MISSING_SEC";
        var errs = UsmValidator.Validate(m);
        Assert.Contains(errs, e => e.Contains("unknown section MISSING_SEC"));
    }

    [Fact]
    public void UnknownMaterialReferenceIsRejected()
    {
        var m = CreateMinimalValidModel();
        m.Sections[0].MaterialId = "MISSING_MAT";
        var errs = UsmValidator.Validate(m);
        Assert.Contains(errs, e => e.Contains("unknown material MISSING_MAT"));
    }

    [Fact]
    public void ZeroLengthMemberIsRejected()
    {
        var m = CreateMinimalValidModel();
        m.Nodes[1].Xyz = new[] { 0.0, 0.0, 0.0 };
        var errs = UsmValidator.Validate(m);
        Assert.Contains(errs, e => e.Contains("zero length"));
    }

    [Fact]
    public void LeftHandedAxesAreRejected()
    {
        var m = CreateMinimalValidModel();
        m.Members[0].LocalAxes.E3 = new[] { 0.0, -1.0, 0.0 };
        var errs = UsmValidator.Validate(m);
        Assert.Contains(errs, e => e.Contains("not orthonormal right-handed"));
    }

    [Fact]
    public void NonUnitAxisVectorIsRejected()
    {
        var m = CreateMinimalValidModel();
        m.Members[0].LocalAxes.E1 = new[] { 0.0, 0.0, 2.0 };
        var errs = UsmValidator.Validate(m);
        Assert.Contains(errs, e => e.Contains("not unit length"));
    }

    [Fact]
    public void InvalidLoadAndComboPatternReferencesAreRejected()
    {
        var m = CreateMinimalValidModel();
        m.Loads.Point.Add(new PointLoad { NodeId = "N999", Pattern = "WIND", Forces = new double[6] });
        m.Combinations.Add(new UsmCombination
        {
            Id = "BAD",
            Factors = new Dictionary<string, double> { ["WIND"] = 1.0 },
        });
        var errs = UsmValidator.Validate(m);
        Assert.Contains(errs, e => e.Contains("PointLoad references unknown node N999"));
        Assert.Contains(errs, e => e.Contains("PointLoad references unknown pattern WIND"));
        Assert.Contains(errs, e => e.Contains("Combination BAD references unknown pattern WIND"));
    }
}
