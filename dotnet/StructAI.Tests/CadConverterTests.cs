using ACadSharp;
using ACadSharp.Blocks;
using ACadSharp.Entities;
using ACadSharp.IO;
using ACadSharp.Tables;
using ACadSharp.Types.Units;
using CSMath;
using Rhino;
using Rhino.FileIO;
using StructAI.Cad;
using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class CadConverterTests : IDisposable
{
    private readonly string _tempDir;

    public CadConverterTests()
    {
        _tempDir = Path.Combine(Path.GetTempPath(), $"structai_cad_test_{Guid.NewGuid():N}");
        Directory.CreateDirectory(_tempDir);
    }

    public void Dispose()
    {
        if (Directory.Exists(_tempDir))
        {
            Directory.Delete(_tempDir, recursive: true);
        }
    }

    private static CadDocument BuildSampleMillimeterCadDocument()
    {
        var doc = new CadDocument();
        doc.Header.InsUnits = UnitsType.Millimeters;

        var colLayer = new Layer("S-COL");
        var beamLayer = new Layer("S-BEAM");
        var slabLayer = new Layer("S-SLAB");
        var hiddenLayer = new Layer("HIDDEN-REF") { IsOn = false };
        var dimLayer = new Layer("DIM");
        doc.Layers.Add(colLayer);
        doc.Layers.Add(beamLayer);
        doc.Layers.Add(slabLayer);
        doc.Layers.Add(hiddenLayer);
        doc.Layers.Add(dimLayer);

        // Two 600x600 closed column polygons at (0,0) and (6000,0) in mm
        foreach (double cx in new[] { 0.0, 6000.0 })
        {
            var colPoly = new LwPolyline
            {
                Layer = colLayer,
                IsClosed = true,
            };
            colPoly.Vertices.Add(new LwPolyline.Vertex(new XY(cx - 300, -300)));
            colPoly.Vertices.Add(new LwPolyline.Vertex(new XY(cx + 300, -300)));
            colPoly.Vertices.Add(new LwPolyline.Vertex(new XY(cx + 300, 300)));
            colPoly.Vertices.Add(new LwPolyline.Vertex(new XY(cx - 300, 300)));
            doc.Entities.Add(colPoly);
        }

        // A 6m beam at Z=0 (to be lifted to elevation=4.0m) + nearby text label H400x200x8x12
        doc.Entities.Add(new Line(new XYZ(0, 0, 0), new XYZ(6000, 0, 0)) { Layer = beamLayer });
        doc.Entities.Add(new TextEntity
        {
            Layer = beamLayer,
            Value = "KL1 H400x200x8x12",
            InsertPoint = new XYZ(3000, 350, 0),
            Height = 250,
        });

        // A block Insert containing an additional perpendicular beam (6m along +Y)
        var block = new BlockRecord("FRAME_BAY");
        block.Entities.Add(new Line(new XYZ(0, 0, 0), new XYZ(0, 6000, 0)));
        doc.BlockRecords.Add(block);
        doc.Entities.Add(new Insert(block)
        {
            Layer = beamLayer,
            InsertPoint = new XYZ(0, 0, 0),
        });

        // Hidden layer & DIM layer lines that must be ignored by default
        doc.Entities.Add(new Line(new XYZ(0, 0, 0), new XYZ(9000, 9000, 0)) { Layer = hiddenLayer });
        doc.Entities.Add(new Line(new XYZ(0, -1000, 0), new XYZ(6000, -1000, 0)) { Layer = dimLayer });

        return doc;
    }

    [Fact]
    public void DwgAndDxfRoundTrip_ProducesValid3dmAndUsmModel()
    {
        var cadDoc = BuildSampleMillimeterCadDocument();
        string dwgPath = Path.Combine(_tempDir, "frame_plan.dwg");
        string dxfPath = Path.Combine(_tempDir, "frame_plan.dxf");
        DwgWriter.Write(dwgPath, cadDoc);
        DxfWriter.Write(dxfPath, cadDoc);

        foreach (string cadPath in new[] { dwgPath, dxfPath })
        {
            CadInspectReport inspect = CadDocumentReader.Inspect(cadPath);
            Assert.Equal("Millimeters", inspect.DetectedInsUnits);
            Assert.Equal(0.001, inspect.AppliedScaleToMeters, 6);
            Assert.Equal(2, inspect.ClosedPolygons.Count);
            Assert.Equal(3, inspect.Lines.Count); // 1 direct beam + 1 block-insert beam + 1 visible DIM line (HIDDEN-REF ignored)
            Assert.DoesNotContain(inspect.Lines, l => l.Layer == "HIDDEN-REF");
            Assert.Single(inspect.Texts);

            string out3dm = Path.Combine(_tempDir, Path.GetExtension(cadPath).TrimStart('.') + "_out.3dm");
            string outUsm = Path.Combine(_tempDir, Path.GetExtension(cadPath).TrimStart('.') + "_out.usm.json");

            CadConvertReport conv = CadConverter.Convert(
                cadPath,
                out3dm,
                outUsm,
                new CadConvertOptions
                {
                    ElevationM = 4.0,
                    StoryHeightM = 4.0,
                    DetectColumnPolygons = true,
                    MatchNearestSectionText = true,
                });

            Assert.True(conv.Ok);
            Assert.Equal(2, conv.ColumnPolygonsExtruded);
            Assert.True(conv.MatchedTextSections >= 1);
            Assert.Equal(4, conv.MemberCount); // 2 columns + 2 beams

            // Verify USM JSON passes full validation
            UsmModel usm = UsmSerializer.Load(outUsm);
            Assert.Empty(UsmValidator.Validate(usm));
            Assert.Contains(usm.Members, m => m.Role == "column" && m.SectionId == "600x600");
            Assert.Contains(usm.Members, m => m.Role == "beam" && m.SectionId == "H400x200x8x12");

            // Verify .3dm is readable by Rhino3dm and preserves units + UserStrings
            using File3dm r3dm = File3dm.Read(out3dm);
            Assert.NotNull(r3dm);
            Assert.Equal(UnitSystem.Meters, r3dm.Settings.ModelUnitSystem);
            Assert.True(r3dm.Objects.Count >= 4);

            var lineObjs = r3dm.Objects.Where(o => o.Geometry is Rhino.Geometry.LineCurve).ToList();
            Assert.Equal(4, lineObjs.Count);
            Assert.Contains(lineObjs, o => o.Attributes.GetUserString("str.section") == "H400x200x8x12");
            Assert.Contains(lineObjs, o => o.Attributes.GetUserString("str.role") == "column");
        }
    }

    [Fact]
    public void MappingRules_ApplyCustomRoleSectionAndSkipUnmappedLayers()
    {
        var cadDoc = new CadDocument();
        cadDoc.Header.InsUnits = UnitsType.Meters;

        var girderLayer = new Layer("GIRDER_MAIN");
        var miscLayer = new Layer("FURNITURE");
        var slabLayer = new Layer("SLAB_TOP");
        cadDoc.Layers.Add(girderLayer);
        cadDoc.Layers.Add(miscLayer);
        cadDoc.Layers.Add(slabLayer);

        cadDoc.Entities.Add(new Line(new XYZ(0, 0, 0), new XYZ(8, 0, 0)) { Layer = girderLayer });
        cadDoc.Entities.Add(new Line(new XYZ(1, 1, 0), new XYZ(2, 1, 0)) { Layer = miscLayer });

        var slab = new LwPolyline { Layer = slabLayer, IsClosed = true };
        slab.Vertices.Add(new LwPolyline.Vertex(new XY(0, 0)));
        slab.Vertices.Add(new LwPolyline.Vertex(new XY(8, 0)));
        slab.Vertices.Add(new LwPolyline.Vertex(new XY(8, 6)));
        slab.Vertices.Add(new LwPolyline.Vertex(new XY(0, 6)));
        cadDoc.Entities.Add(slab);

        string dxfPath = Path.Combine(_tempDir, "mapped.dxf");
        DxfWriter.Write(dxfPath, cadDoc);

        string outUsm = Path.Combine(_tempDir, "mapped.usm.json");
        var mapping = new CadConversionMapping
        {
            ProjectName = "MappedBay",
            IgnoreUnmappedLayers = true,
            Layers = new Dictionary<string, CadLayerRule>(StringComparer.OrdinalIgnoreCase)
            {
                ["GIRDER_MAIN"] = new CadLayerRule
                {
                    Role = "beam",
                    Section = "H500x250x10x16",
                    Material = "Q355",
                    ElevationM = 5.0,
                },
                ["SLAB_TOP"] = new CadLayerRule
                {
                    Role = "slab",
                    ThicknessM = 0.15,
                    Material = "C30",
                    ElevationM = 5.0,
                },
            },
        };

        CadConvertReport report = CadConverter.Convert(
            dxfPath,
            output3dmPath: null,
            outputUsmPath: outUsm,
            new CadConvertOptions { Mapping = mapping });

        Assert.Equal(1, report.MemberCount);
        Assert.Equal(1, report.AreaCount);

        UsmModel usm = UsmSerializer.Load(outUsm);
        Assert.Equal("MappedBay", usm.Meta.Project);
        Assert.Equal("H500x250x10x16", usm.Members[0].SectionId);
        Assert.Single(usm.Areas);
        Assert.All(usm.Nodes, n => Assert.Equal(5.0, n.Xyz[2], 6));
    }

    [Fact]
    public void ConcentricSteelColumnsAndStitchedLooseColumnLines_DeduplicateAndInferBoxSection()
    {
        var cadDoc = new CadDocument();
        cadDoc.Header.InsUnits = UnitsType.Millimeters;

        var steelCol = new Layer("S-STEL-COLS");
        var rcCol = new Layer("S-COLS");
        var rcColEdge = new Layer("S-COLS-LINE");
        cadDoc.Layers.Add(steelCol);
        cadDoc.Layers.Add(rcCol);
        cadDoc.Layers.Add(rcColEdge);

        // 1 concentric hollow box steel column (500x500 outer + 460x460 inner -> BOX500x500x20)
        foreach (double half in new[] { 250.0, 230.0 })
        {
            var p = new LwPolyline { Layer = steelCol, IsClosed = true };
            p.Vertices.Add(new LwPolyline.Vertex(new XY(-half, -half)));
            p.Vertices.Add(new LwPolyline.Vertex(new XY(half, -half)));
            p.Vertices.Add(new LwPolyline.Vertex(new XY(half, half)));
            p.Vertices.Add(new LwPolyline.Vertex(new XY(-half, half)));
            cadDoc.Entities.Add(p);
        }

        // 1 perimeter 1200x1200 RC column split as 3 loose lines on S-COLS + 1 closing edge on S-COLS-LINE
        double cx = 6000.0;
        cadDoc.Entities.Add(new Line(new XYZ(cx - 600, -600, 0), new XYZ(cx + 600, -600, 0)) { Layer = rcCol });
        cadDoc.Entities.Add(new Line(new XYZ(cx + 600, -600, 0), new XYZ(cx + 600, 600, 0)) { Layer = rcCol });
        cadDoc.Entities.Add(new Line(new XYZ(cx + 600, 600, 0), new XYZ(cx - 600, 600, 0)) { Layer = rcCol });
        cadDoc.Entities.Add(new Line(new XYZ(cx - 600, 600, 0), new XYZ(cx - 600, -600, 0)) { Layer = rcColEdge });

        string dwgPath = Path.Combine(_tempDir, "hollow_and_stitched.dwg");
        string outUsm = Path.Combine(_tempDir, "hollow_and_stitched.usm.json");
        DwgWriter.Write(dwgPath, cadDoc);

        CadConvertReport report = CadConverter.Convert(
            dwgPath,
            output3dmPath: null,
            outputUsmPath: outUsm,
            new CadConvertOptions { ElevationM = 4.0, StoryHeightM = 4.0 });

        Assert.Equal(2, report.ColumnPolygonsExtruded);
        Assert.Equal(2, report.MemberCount);

        UsmModel usm = UsmSerializer.Load(outUsm);
        Assert.Contains(usm.Members, m => m.Role == "column" && m.SectionId == "BOX500x500x20");
        Assert.Contains(usm.Members, m => m.Role == "column" && m.SectionId == "1200x1200");
    }

    [Fact]
    public void DoubleLineBeamsSetbackExtensionAndHingeTicks_ProduceConnectedFrameWithReleases()
    {
        var cadDoc = new CadDocument();
        cadDoc.Header.InsUnits = UnitsType.Millimeters;

        var colLayer = new Layer("S-COLS");
        var rcBeamLayer = new Layer("S-BEAM");
        var steelBeamLayer = new Layer("S-STEL-BEAM");
        var hingeLayer = new Layer("S-STEL-HCJS");
        var textLayer = new Layer("S-BW-SECTEXT");
        cadDoc.Layers.Add(colLayer);
        cadDoc.Layers.Add(rcBeamLayer);
        cadDoc.Layers.Add(steelBeamLayer);
        cadDoc.Layers.Add(hingeLayer);
        cadDoc.Layers.Add(textLayer);

        // Two 1200x1200 columns at (0,0) and (8000,0)
        foreach (double cx in new[] { 0.0, 8000.0 })
        {
            var col = new LwPolyline { Layer = colLayer, IsClosed = true };
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx - 600, -600)));
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx + 600, -600)));
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx + 600, 600)));
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx - 600, 600)));
            cadDoc.Entities.Add(col);
        }

        // Double-line RC girder spanning between column faces: x = 600..7400, y = +/-200 (400mm wide)
        cadDoc.Entities.Add(new Line(new XYZ(600, 200, 0), new XYZ(7400, 200, 0)) { Layer = rcBeamLayer });
        cadDoc.Entities.Add(new Line(new XYZ(600, -200, 0), new XYZ(7400, -200, 0)) { Layer = rcBeamLayer });
        cadDoc.Entities.Add(new TextEntity
        {
            Layer = textLayer,
            Value = "400x1000",
            InsertPoint = new XYZ(4000, 350, 0),
            Height = 200,
        });

        // Secondary steel beam stopping 300mm short of girder centerline at (4000, 0), running to (4000, 5000), with hinge tick at (4000, 300)
        cadDoc.Entities.Add(new Line(new XYZ(4000, 300, 0), new XYZ(4000, 5000, 0)) { Layer = steelBeamLayer });
        cadDoc.Entities.Add(new Line(new XYZ(3900, 300, 0), new XYZ(4100, 300, 0)) { Layer = hingeLayer });

        string dwgPath = Path.Combine(_tempDir, "option_b_frame.dwg");
        string outUsm = Path.Combine(_tempDir, "option_b_frame.usm.json");
        string out3dm = Path.Combine(_tempDir, "option_b_frame.3dm");
        DwgWriter.Write(dwgPath, cadDoc);

        var mapping = new CadConversionMapping
        {
            ProjectName = "OptionBUnit",
            Unit = "mm",
            ElevationM = 0.0,
            StoryHeightM = 4.0,
            ExtendBeamEndsM = 0.75,
            SplitIntersections = true,
            Layers = new Dictionary<string, CadLayerRule>(StringComparer.OrdinalIgnoreCase)
            {
                ["S-COLS"] = new CadLayerRule { Role = "column", Material = "C35", DetectClosedColumns = true },
                ["S-BEAM"] = new CadLayerRule { Role = "beam", Material = "C35", DoubleLineBeams = true },
                ["S-STEL-BEAM"] = new CadLayerRule { Role = "beam", Section = "H400x200x8x12", Material = "Q355" },
                ["S-STEL-HCJS"] = new CadLayerRule { IsHingeMarker = true },
                ["S-BW-SECTEXT"] = new CadLayerRule { Skip = true },
            },
        };

        CadConvertReport report = CadConverter.Convert(dwgPath, out3dm, outUsm, new CadConvertOptions { Mapping = mapping });
        Assert.True(report.Ok);

        // Expect: 2 columns + 2 RC girder halves (split at midspan x=4m) + 1 steel secondary beam = 5 members
        UsmModel usm = UsmSerializer.Load(outUsm);
        Assert.Empty(UsmValidator.Validate(usm));
        Assert.Equal(5, usm.Members.Count);

        var rcBeams = usm.Members.Where(m => m.SectionId == "400x1000").ToList();
        Assert.Equal(2, rcBeams.Count);

        var steelSec = usm.Members.Single(m => m.SectionId == "H400x200x8x12");
        Assert.True(steelSec.ReleasesI[4] && steelSec.ReleasesI[5]); // Pinned at girder T-junction

        // Girder ends should connect directly to column top nodes at (0,0,0) and (8,0,0)
        Assert.Contains(usm.Nodes, n => Math.Abs(n.Xyz[0] - 4.0) < 1e-6 && Math.Abs(n.Xyz[1]) < 1e-6);
        using File3dm r3dm = File3dm.Read(out3dm);
        Assert.Contains(r3dm.Objects, o => o.Attributes.GetUserString("str.release")?.Contains("i:000011") == true);
    }

    [Fact]
    public void EccentricPerimeterBeam_StaysStrictlyOrthogonalAndConnectsViaShortLink()
    {
        var cadDoc = new CadDocument();
        cadDoc.Header.InsUnits = UnitsType.Millimeters;

        var colLayer = new Layer("S-COLS");
        var beamLayer = new Layer("S-BEAM");
        var edgeLayer = new Layer("S-BEAM-LINE");
        cadDoc.Layers.Add(colLayer);
        cadDoc.Layers.Add(beamLayer);
        cadDoc.Layers.Add(edgeLayer);

        // Two 1200x1200 perimeter columns centered at (0,0) and (8000,0)
        foreach (double cx in new[] { 0.0, 8000.0 })
        {
            var col = new LwPolyline { Layer = colLayer, IsClosed = true };
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx - 600, -600)));
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx + 600, -600)));
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx + 600, 600)));
            col.Vertices.Add(new LwPolyline.Vertex(new XY(cx - 600, 600)));
            cadDoc.Entities.Add(col);
        }

        // Flush top eccentric perimeter beam: outer edge y=600, inner edge y=300 -> centerline y=450mm (0.45m eccentric!)
        cadDoc.Entities.Add(new Line(new XYZ(600, 600, 0), new XYZ(7400, 600, 0)) { Layer = edgeLayer });
        cadDoc.Entities.Add(new Line(new XYZ(600, 300, 0), new XYZ(7400, 300, 0)) { Layer = beamLayer });

        // Left perimeter vertical beam: outer edge x=-600, inner edge x=-300 -> centerline x=-450mm (-0.45m eccentric!)
        cadDoc.Entities.Add(new Line(new XYZ(-600, -5000, 0), new XYZ(-600, -600, 0)) { Layer = edgeLayer });
        cadDoc.Entities.Add(new Line(new XYZ(-300, -5000, 0), new XYZ(-300, -600, 0)) { Layer = beamLayer });

        string dwgPath = Path.Combine(_tempDir, "eccentric_corner.dwg");
        string outUsm = Path.Combine(_tempDir, "eccentric_corner.usm.json");
        DwgWriter.Write(dwgPath, cadDoc);

        var mapping = new CadConversionMapping
        {
            ProjectName = "EccentricCorner",
            Unit = "mm",
            ElevationM = 0.0,
            StoryHeightM = 4.0,
            ExtendBeamEndsM = 0.85,
            SplitIntersections = true,
            Layers = new Dictionary<string, CadLayerRule>(StringComparer.OrdinalIgnoreCase)
            {
                ["S-COLS"] = new CadLayerRule { Role = "column", DetectClosedColumns = true },
                ["S-BEAM"] = new CadLayerRule { Role = "beam", DoubleLineBeams = true },
                ["S-BEAM-LINE"] = new CadLayerRule { Role = "beam", DoubleLineBeams = true },
            },
        };

        CadConvertReport report = CadConverter.Convert(dwgPath, null, outUsm, new CadConvertOptions { Mapping = mapping });
        Assert.True(report.Ok);

        UsmModel usm = UsmSerializer.Load(outUsm);
        var nodeMap = usm.Nodes.ToDictionary(n => n.Id);
        // Perimeter beams snap onto straight column-center axes (0,0)-(8,0) with local 0.45m eccentricity recorded!
        Assert.Contains(usm.Nodes, n => Math.Abs(n.Xyz[0]) < 1e-4 && Math.Abs(n.Xyz[1]) < 1e-4);
        Assert.Contains(usm.Nodes, n => Math.Abs(n.Xyz[0] - 8.0) < 1e-4 && Math.Abs(n.Xyz[1]) < 1e-4);
        var beams = usm.Members.Where(m => m.Role == "beam").ToList();
        Assert.Equal(2, beams.Count);
        Assert.All(beams, b =>
        {
            Assert.True(Math.Abs(b.OffsetLocal[2]) > 0.40 && Math.Abs(b.OffsetLocal[2]) < 0.50,
                $"Expected 0.45m lateral local offset on eccentric beam {b.Id}, got [{string.Join(",", b.OffsetLocal)}]");
            var a = nodeMap[b.INode].Xyz;
            var e = nodeMap[b.JNode].Xyz;
            Assert.True(Math.Abs(a[0] - e[0]) < 1e-4 || Math.Abs(a[1] - e[1]) < 1e-4,
                $"Beam {b.Id} tilted diagonally: ({a[0]},{a[1]})->({e[0]},{e[1]})");
        });
    }

    [Fact]
    public void SteelScheduleTableAndCrossLayerColumns_ResolveBoxAndHSectionsWithHinges()
    {
        var cadDoc = new CadDocument();
        cadDoc.Header.InsUnits = UnitsType.Millimeters;

        var colsLayer = new Layer("S-COLS");
        var stelColsLayer = new Layer("S-STEL-COLS");
        var stelBeamLayer = new Layer("S-STEL-BEAM");
        var hingeLayer = new Layer("S-STEL-HCJS");
        var colCodeLayer = new Layer("STLayerSet-ColCode");
        var beamCodeLayer = new Layer("STLayerSet-BeamCode");
        var textLayer = new Layer("STLayerSet-Text");
        foreach (var lyr in new[] { colsLayer, stelColsLayer, stelBeamLayer, hingeLayer, colCodeLayer, beamCodeLayer, textLayer })
        {
            cadDoc.Layers.Add(lyr);
        }

        // Duplicate 600x600 hollow box columns across S-COLS AND S-STEL-COLS at (0,0) and (8000,0)
        foreach (double cx in new[] { 0.0, 8000.0 })
        {
            foreach (var lyr in new[] { colsLayer, stelColsLayer })
            {
                foreach (double half in new[] { 300.0, 280.0 })
                {
                    var poly = new LwPolyline { Layer = lyr, IsClosed = true };
                    poly.Vertices.Add(new LwPolyline.Vertex(new XY(cx - half, -half)));
                    poly.Vertices.Add(new LwPolyline.Vertex(new XY(cx + half, -half)));
                    poly.Vertices.Add(new LwPolyline.Vertex(new XY(cx + half, half)));
                    poly.Vertices.Add(new LwPolyline.Vertex(new XY(cx - half, half)));
                    cadDoc.Entities.Add(poly);
                }
            }

            // Leader lines + column code GKZ60-1 offset 1500mm away
            cadDoc.Entities.Add(new Line(new XYZ(cx + 250, 250, 0), new XYZ(cx + 900, 1200, 0)) { Layer = colCodeLayer });
            cadDoc.Entities.Add(new Line(new XYZ(cx + 900, 1200, 0), new XYZ(cx + 1500, 1200, 0)) { Layer = colCodeLayer });
            cadDoc.Entities.Add(new TextEntity
            {
                Layer = colCodeLayer,
                Value = "GKZ60-1",
                InsertPoint = new XYZ(cx + 1500, 1250, 0),
                Height = 200,
            });
        }

        // Single-line steel girder stopping 350mm short of column centers, with hinge markers at ends
        cadDoc.Entities.Add(new Line(new XYZ(350, 0, 0), new XYZ(7650, 0, 0)) { Layer = stelBeamLayer });
        cadDoc.Entities.Add(new Line(new XYZ(350, -100, 0), new XYZ(350, 100, 0)) { Layer = hingeLayer });
        cadDoc.Entities.Add(new Line(new XYZ(7650, -100, 0), new XYZ(7650, 100, 0)) { Layer = hingeLayer });
        cadDoc.Entities.Add(new TextEntity
        {
            Layer = beamCodeLayer,
            Value = "GKL70-1",
            InsertPoint = new XYZ(4000, 150, 0),
            Height = 200,
        });

        // Schedule table placed at X = 30000mm
        void AddCell(double xMm, double yMm, string txt) => cadDoc.Entities.Add(new TextEntity
        {
            Layer = textLayer,
            Value = txt,
            InsertPoint = new XYZ(xMm, yMm, 0),
            Height = 250,
        });
        AddCell(30000, 20000, "构件编号");
        AddCell(33000, 20000, "截面尺寸");
        AddCell(37000, 20000, "材质");
        AddCell(30000, 19000, "GKZ60-1");
        AddCell(33000, 19000, "□600x600x20x20");
        AddCell(37000, 19000, "S355");
        AddCell(30000, 18000, "GKL70-1");
        AddCell(33000, 18000, "HN700X300X13X24");
        AddCell(37000, 18000, "S355");

        string dwgPath = Path.Combine(_tempDir, "steel_schedule.dwg");
        string outUsm = Path.Combine(_tempDir, "steel_schedule.usm.json");
        DwgWriter.Write(dwgPath, cadDoc);

        var mapping = new CadConversionMapping
        {
            ProjectName = "SteelScheduleUnit",
            Unit = "mm",
            ElevationM = 9.422,
            StoryHeightM = 4.0,
            IgnoreUnmappedLayers = true,
            ExtendBeamEndsM = 0.60,
            SplitIntersections = true,
            Layers = new Dictionary<string, CadLayerRule>(StringComparer.OrdinalIgnoreCase)
            {
                ["S-COLS"] = new CadLayerRule { Role = "column", DetectClosedColumns = true },
                ["S-STEL-COLS"] = new CadLayerRule { Role = "column", DetectClosedColumns = true },
                ["S-STEL-BEAM"] = new CadLayerRule { Role = "beam" },
                ["S-STEL-HCJS"] = new CadLayerRule { IsHingeMarker = true },
                ["STLayerSet-ColCode"] = new CadLayerRule { IsLeader = true },
                ["STLayerSet-BeamCode"] = new CadLayerRule { Skip = true },
                ["STLayerSet-Text"] = new CadLayerRule { Skip = true },
            },
        };

        CadConvertReport report = CadConverter.Convert(dwgPath, null, outUsm, new CadConvertOptions { Mapping = mapping });
        Assert.True(report.Ok);
        Assert.Equal(2, report.ColumnPolygonsExtruded);
        Assert.Equal(3, report.MemberCount);

        UsmModel usm = UsmSerializer.Load(outUsm);
        Assert.Empty(UsmValidator.Validate(usm));
        Assert.Contains(usm.Materials, m => m.Id == "S355" && m.Type == "steel" && m.Fy.HasValue && Math.Abs(m.Fy.Value - 355000.0) < 1e-3);

        var secMap = usm.Sections.ToDictionary(s => s.Id);
        var cols = usm.Members.Where(m => m.Role == "column").ToList();
        Assert.Equal(2, cols.Count);
        Assert.All(cols, c =>
        {
            Assert.Equal("BOX600x600x20x20", c.SectionId);
            Assert.Equal("S355", secMap[c.SectionId].MaterialId);
        });

        var girder = usm.Members.Single(m => m.Role == "beam");
        Assert.Equal("HN700X300X13X24", girder.SectionId);
        Assert.Equal("S355", secMap[girder.SectionId].MaterialId);
        Assert.True(girder.ReleasesI[4] && girder.ReleasesI[5]);
        Assert.True(girder.ReleasesJ[4] && girder.ReleasesJ[5]);
    }
}
