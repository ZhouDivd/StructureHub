using System.Buffers.Binary;
using System.Drawing;
using System.Text;
using System.Text.Json;
using Rhino;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using StructAI.Cad;
using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class Rhino3dmSceneExtractorTests : IDisposable
{
    private readonly string _tempDir;

    public Rhino3dmSceneExtractorTests()
    {
        _tempDir = Path.Combine(Path.GetTempPath(), $"structai_3dm_glb_test_{Guid.NewGuid():N}");
        Directory.CreateDirectory(_tempDir);
    }

    public void Dispose()
    {
        if (Directory.Exists(_tempDir))
        {
            Directory.Delete(_tempDir, recursive: true);
        }
    }

    private static Mesh CreateUnitBoxMesh(double dx, double dy, double dz)
    {
        var mesh = new Mesh();
        // 8 vertices of [0..dx] x [0..dy] x [0..dz] in Rhino Z-up
        mesh.Vertices.Add(0, 0, 0);     // 0
        mesh.Vertices.Add(dx, 0, 0);    // 1
        mesh.Vertices.Add(dx, dy, 0);   // 2
        mesh.Vertices.Add(0, dy, 0);    // 3
        mesh.Vertices.Add(0, 0, dz);    // 4
        mesh.Vertices.Add(dx, 0, dz);   // 5
        mesh.Vertices.Add(dx, dy, dz);  // 6
        mesh.Vertices.Add(0, dy, dz);   // 7

        // 6 outward-oriented quads (12 triangles)
        mesh.Faces.AddFace(0, 3, 2, 1); // bottom (-Z)
        mesh.Faces.AddFace(4, 5, 6, 7); // top (+Z)
        mesh.Faces.AddFace(0, 1, 5, 4); // front (-Y)
        mesh.Faces.AddFace(2, 3, 7, 6); // back (+Y)
        mesh.Faces.AddFace(0, 4, 7, 3); // left (-X)
        mesh.Faces.AddFace(1, 2, 6, 5); // right (+X)
        mesh.Normals.ComputeNormals();
        mesh.Compact();
        return mesh;
    }

    private static Mesh CreateSingleQuadMesh(double x0, double y0, double z0, double x1, double y1, double z1)
    {
        var mesh = new Mesh();
        mesh.Vertices.Add(x0, y0, z0);
        mesh.Vertices.Add(x1, y0, z0);
        mesh.Vertices.Add(x1, y1, z1);
        mesh.Vertices.Add(x0, y1, z1);
        mesh.Faces.AddFace(0, 1, 2, 3);
        mesh.Normals.ComputeNormals();
        return mesh;
    }

    [Fact]
    public void ExtractToGlb_MillimeterSceneWithLayerColorGlassAndMirroredBlock_ProducesValidGlb()
    {
        string in3dm = Path.Combine(_tempDir, "arch_facade.3dm");
        string outGlb = Path.Combine(_tempDir, "arch_facade.glb");

        using (var doc = new File3dm())
        {
            doc.Settings.ModelUnitSystem = UnitSystem.Millimeters;

            // Layer 1: Facade (opaque steel-blue color)
            int facadeLayerIdx = doc.AllLayers.AddLayer("Facade", Color.FromArgb(255, 100, 150, 200));

            // Layer 2: CurtainWall (transparent glass material on layer)
            var glassMat = new Material
            {
                Name = "LowIronGlass",
                DiffuseColor = Color.FromArgb(255, 140, 205, 255),
                Transparency = 0.65,
            };
            int glassMatIdx = doc.AllMaterials.AddMaterial(glassMat);

            var glassLayer = new Layer
            {
                Name = "CurtainWall",
                Color = Color.LightSkyBlue,
                RenderMaterialIndex = glassMatIdx,
                IsVisible = true,
            };
            doc.AllLayers.Add(glassLayer);
            int glassLayerIdx = doc.AllLayers.FindName("CurtainWall", Guid.Empty)!.Index;

            // Layer 3: Hidden layer (must be skipped)
            var hiddenLayer = new Layer
            {
                Name = "HiddenRef",
                Color = Color.Red,
                IsVisible = false,
            };
            doc.AllLayers.Add(hiddenLayer);
            int hiddenLayerIdx = doc.AllLayers.FindName("HiddenRef", Guid.Empty)!.Index;

            // 1) Box mesh on Facade: 1000mm x 2000mm x 3000mm -> 1m x 2m x 3m (12 triangles)
            var facadeAttrs = new ObjectAttributes
            {
                LayerIndex = facadeLayerIdx,
                ColorSource = ObjectColorSource.ColorFromLayer,
                MaterialSource = ObjectMaterialSource.MaterialFromLayer,
            };
            doc.Objects.AddMesh(CreateUnitBoxMesh(1000.0, 2000.0, 3000.0), facadeAttrs);

            // 2) Glass panel on CurtainWall: vertical quad at Y=0, X in [0..2000], Z in [0..3000] (2 triangles)
            var glassAttrs = new ObjectAttributes
            {
                LayerIndex = glassLayerIdx,
                MaterialSource = ObjectMaterialSource.MaterialFromLayer,
            };
            doc.Objects.AddMesh(CreateSingleQuadMesh(0.0, 0.0, 0.0, 2000.0, 0.0, 3000.0), glassAttrs);

            // 3) Hidden layer mesh + hidden object on visible layer (must both be skipped)
            doc.Objects.AddMesh(
                CreateUnitBoxMesh(50000.0, 50000.0, 50000.0),
                new ObjectAttributes { LayerIndex = hiddenLayerIdx });
            doc.Objects.AddMesh(
                CreateUnitBoxMesh(40000.0, 40000.0, 40000.0),
                new ObjectAttributes { LayerIndex = facadeLayerIdx, Visible = false });

            // 4) Block instance with mirrored transform (det < 0) on Facade layer:
            //    500mm x 500mm x 500mm box mirrored across X=0 and shifted by +4000mm in X (12 triangles)
            var blockProtoMesh = CreateUnitBoxMesh(500.0, 500.0, 500.0);
            var blockProtoAttrs = new ObjectAttributes
            {
                LayerIndex = facadeLayerIdx,
                ColorSource = ObjectColorSource.ColorFromParent,
                MaterialSource = ObjectMaterialSource.MaterialFromParent,
            };
            int idefIdx = doc.AllInstanceDefinitions.Add(
                "FinBlock",
                "Mirrored architectural fin",
                Point3d.Origin,
                blockProtoMesh,
                blockProtoAttrs);
            Transform mirrorX = Transform.Mirror(Plane.WorldYZ);
            Transform shiftX = Transform.Translation(4000.0, 0.0, 0.0);
            Transform composed = shiftX * mirrorX;
            Assert.True(composed.Determinant < 0.0);
            doc.Objects.AddInstanceObject(idefIdx, composed, facadeAttrs);

            Assert.True(doc.Write(in3dm, 7));
        }

        SceneExtractReport report = Rhino3dmSceneExtractor.ExtractToGlb(in3dm, outGlb);

        Assert.True(report.Ok);
        Assert.True(File.Exists(outGlb));
        Assert.Equal(0.001, report.UnitScaleToM, 6);
        Assert.Equal(2, report.MeshCount); // Facade (box + mirrored block batched) + CurtainWall (glass)
        Assert.Equal(26, report.TriangleCount); // 12 + 2 + 12
        Assert.Equal(78, report.VertexCount);
        Assert.Contains("Facade", report.Layers);
        Assert.Contains("CurtainWall", report.Layers);
        Assert.DoesNotContain("HiddenRef", report.Layers);

        // Bounds in glTF Y-up meters:
        // Rhino X: [0..4000] mm -> glTF X: [0..4.0] m (mirrored box occupies X in [3.5..4.0])
        // Rhino Z: [0..3000] mm -> glTF Y: [0..3.0] m
        // Rhino Y: [0..2000] mm -> glTF Z: [-2.0..0] m
        Assert.NotNull(report.BoundsYup);
        Assert.Equal(0.0, report.BoundsYup!.Min[0], 3);
        Assert.Equal(0.0, report.BoundsYup.Min[1], 3);
        Assert.Equal(-2.0, report.BoundsYup.Min[2], 3);
        Assert.Equal(4.0, report.BoundsYup.Max[0], 3);
        Assert.Equal(3.0, report.BoundsYup.Max[1], 3);
        Assert.Equal(0.0, report.BoundsYup.Max[2], 3);

        // Validate binary GLB structure byte-by-byte
        byte[] glb = File.ReadAllBytes(outGlb);
        Assert.True(glb.Length >= 28);

        uint magic = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(0, 4));
        uint version = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(4, 4));
        uint totalLen = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(8, 4));
        Assert.Equal(GlbBinaryWriter.GlbMagic, magic);
        Assert.Equal(2u, version);
        Assert.Equal((uint)glb.Length, totalLen);

        uint jsonChunkLen = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(12, 4));
        uint jsonChunkType = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(16, 4));
        Assert.Equal(GlbBinaryWriter.JsonChunkType, jsonChunkType);
        Assert.Equal(0u, jsonChunkLen % 4u);

        int binHeaderOffset = 20 + (int)jsonChunkLen;
        uint binChunkLen = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(binHeaderOffset, 4));
        uint binChunkType = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(binHeaderOffset + 4, 4));
        Assert.Equal(GlbBinaryWriter.BinChunkType, binChunkType);
        Assert.Equal(0u, binChunkLen % 4u);
        Assert.Equal(glb.Length, binHeaderOffset + 8 + (int)binChunkLen);

        string jsonText = Encoding.UTF8.GetString(glb, 20, (int)jsonChunkLen).TrimEnd(' ');
        using JsonDocument gltfDoc = JsonDocument.Parse(jsonText);
        JsonElement root = gltfDoc.RootElement;

        Assert.Equal("2.0", root.GetProperty("asset").GetProperty("version").GetString());
        Assert.Equal(2, root.GetProperty("meshes").GetArrayLength());
        Assert.Equal(2, root.GetProperty("materials").GetArrayLength());

        // Check materials: one OPAQUE (Facade) and one BLEND (CurtainWall glass)
        var materials = root.GetProperty("materials").EnumerateArray().ToList();
        JsonElement facadeMat = materials.Single(m => m.GetProperty("name").GetString() == "Facade_mat");
        JsonElement glassMatJson = materials.Single(m => m.GetProperty("name").GetString() == "CurtainWall_mat");

        Assert.Equal("OPAQUE", facadeMat.GetProperty("alphaMode").GetString());
        Assert.True(facadeMat.GetProperty("doubleSided").GetBoolean());
        // Verify sRGB->linear conversion for R=100 (sRGB 0.392 -> linear ~0.1274)
        double linR = facadeMat.GetProperty("pbrMetallicRoughness").GetProperty("baseColorFactor")[0].GetDouble();
        Assert.InRange(linR, 0.12, 0.14);

        Assert.Equal("BLEND", glassMatJson.GetProperty("alphaMode").GetString());
        double glassAlpha = glassMatJson.GetProperty("pbrMetallicRoughness").GetProperty("baseColorFactor")[3].GetDouble();
        Assert.InRange(glassAlpha, 0.34, 0.36);
        double glassRoughness = glassMatJson.GetProperty("pbrMetallicRoughness").GetProperty("roughnessFactor").GetDouble();
        Assert.InRange(glassRoughness, 0.10, 0.15);

        // Verify every POSITION accessor has exact min/max and verify BIN normals match cross(v1-v0, v2-v0)
        int binDataOffset = binHeaderOffset + 8;
        var bufferViews = root.GetProperty("bufferViews").EnumerateArray().ToList();
        var accessors = root.GetProperty("accessors").EnumerateArray().ToList();

        for (int m = 0; m < 2; m++)
        {
            JsonElement posAcc = accessors[m * 2];
            JsonElement normAcc = accessors[m * 2 + 1];

            Assert.Equal(5126, posAcc.GetProperty("componentType").GetInt32());
            Assert.Equal("VEC3", posAcc.GetProperty("type").GetString());
            Assert.Equal(3, posAcc.GetProperty("min").GetArrayLength());
            Assert.Equal(3, posAcc.GetProperty("max").GetArrayLength());

            int vCount = posAcc.GetProperty("count").GetInt32();
            Assert.Equal(0, vCount % 3);
            Assert.Equal(vCount, normAcc.GetProperty("count").GetInt32());

            int posByteOffset = bufferViews[posAcc.GetProperty("bufferView").GetInt32()].GetProperty("byteOffset").GetInt32();
            int normByteOffset = bufferViews[normAcc.GetProperty("bufferView").GetInt32()].GetProperty("byteOffset").GetInt32();

            for (int t = 0; t < vCount; t += 3)
            {
                float[] p = new float[9];
                float[] n = new float[9];
                for (int k = 0; k < 9; k++)
                {
                    p[k] = BinaryPrimitives.ReadSingleLittleEndian(glb.AsSpan(binDataOffset + posByteOffset + (t * 3 + k) * 4, 4));
                    n[k] = BinaryPrimitives.ReadSingleLittleEndian(glb.AsSpan(binDataOffset + normByteOffset + (t * 3 + k) * 4, 4));
                }

                Assert.True(GlbBinaryWriter.TryComputeTriangleNormal(
                    p[0], p[1], p[2],
                    p[3], p[4], p[5],
                    p[6], p[7], p[8],
                    out float fx, out float fy, out float fz));

                for (int vi = 0; vi < 3; vi++)
                {
                    float vx = n[vi * 3], vy = n[vi * 3 + 1], vz = n[vi * 3 + 2];
                    float len = MathF.Sqrt(vx * vx + vy * vy + vz * vz);
                    Assert.InRange(len, 0.99f, 1.01f);
                    float dot = vx * fx + vy * fy + vz * fz;
                    Assert.True(dot > 0.0f, $"Normal dot product with cross(v1-v0,v2-v0) must be positive, got {dot}.");
                }
            }
        }
    }

    [Fact]
    public void ExtractToGlb_BrepWithoutCachedRenderMesh_ReturnsOkFalseAndExitCode2()
    {
        string in3dm = Path.Combine(_tempDir, "unmeshed_brep.3dm");
        string outGlb = Path.Combine(_tempDir, "unmeshed_brep.glb");
        string reportJson = Path.Combine(_tempDir, "report.json");

        using (var doc = new File3dm())
        {
            doc.Settings.ModelUnitSystem = UnitSystem.Meters;
            var box = new BoundingBox(new Point3d(0, 0, 0), new Point3d(5, 5, 5));
            Brep brep = Brep.CreateFromBox(box);
            doc.Objects.AddBrep(brep);
            Assert.True(doc.Write(in3dm, 7));
        }

        int exitCode = Program.Main(["extract-3dm", "--in", in3dm, "--out", outGlb, "--json", reportJson]);
        Assert.Equal(2, exitCode);
        Assert.False(File.Exists(outGlb));
        Assert.True(File.Exists(reportJson));

        using JsonDocument parsed = JsonDocument.Parse(File.ReadAllText(reportJson));
        Assert.False(parsed.RootElement.GetProperty("ok").GetBoolean());
        Assert.Equal(0, parsed.RootElement.GetProperty("triangle_count").GetInt32());
        Assert.Equal(1, parsed.RootElement.GetProperty("breps_missing_render_mesh").GetInt32());
        Assert.True(parsed.RootElement.GetProperty("warnings").GetArrayLength() >= 1);
    }

    [Fact]
    public void CliExtract3dm_ValidFile_ReturnsZeroAndWritesJsonReport()
    {
        string in3dm = Path.Combine(_tempDir, "cli_box.3dm");
        string outGlb = Path.Combine(_tempDir, "cli_box.glb");
        string reportJson = Path.Combine(_tempDir, "cli_report.json");

        using (var doc = new File3dm())
        {
            doc.Settings.ModelUnitSystem = UnitSystem.Meters;
            int lyr = doc.AllLayers.AddLayer("Roof", Color.SlateGray);
            doc.Objects.AddMesh(CreateUnitBoxMesh(2.0, 3.0, 1.0), new ObjectAttributes { LayerIndex = lyr });
            Assert.True(doc.Write(in3dm, 7));
        }

        int exitCode = Program.Main(["extract-3dm", "--in", in3dm, "--out", outGlb, "--json", reportJson]);
        Assert.Equal(0, exitCode);
        Assert.True(File.Exists(outGlb));
        Assert.True(File.Exists(reportJson));

        using JsonDocument parsed = JsonDocument.Parse(File.ReadAllText(reportJson));
        Assert.True(parsed.RootElement.GetProperty("ok").GetBoolean());
        Assert.Equal(12, parsed.RootElement.GetProperty("triangle_count").GetInt32());
        Assert.Equal(1.0, parsed.RootElement.GetProperty("unit_scale_to_m").GetDouble(), 6);
    }

    [Fact]
    public void ExtractToGlb_PhysicallyBasedMaterialAndVertexColors_PreservesLinearColors()
    {
        string in3dm = Path.Combine(_tempDir, "pbr_and_vcol.3dm");
        string outGlb = Path.Combine(_tempDir, "pbr_and_vcol.glb");

        using (var doc = new File3dm())
        {
            doc.Settings.ModelUnitSystem = UnitSystem.Meters;

            int pbrLayer = doc.AllLayers.AddLayer("PbrGlass", Color.White);
            int vcLayer = doc.AllLayers.AddLayer("VertexColored", Color.White);

            var pbrMat = new Material { Name = "TintedCopperPBR" };
            pbrMat.ToPhysicallyBased();
            pbrMat.PhysicallyBased.BaseColor = new global::Rhino.Display.Color4f(Color.FromArgb(255, 220, 120, 60));
            pbrMat.PhysicallyBased.Metallic = 0.85;
            pbrMat.PhysicallyBased.Roughness = 0.25;
            pbrMat.PhysicallyBased.Opacity = 0.60;
            int pbrMatIdx = doc.AllMaterials.AddMaterial(pbrMat);

            var pbrAttrs = new ObjectAttributes
            {
                LayerIndex = pbrLayer,
                ColorSource = ObjectColorSource.ColorFromMaterial,
                MaterialSource = ObjectMaterialSource.MaterialFromObject,
                MaterialIndex = pbrMatIdx,
            };
            doc.Objects.AddMesh(CreateSingleQuadMesh(0.0, 0.0, 0.0, 2.0, 0.0, 2.0), pbrAttrs);

            Mesh vcMesh = CreateSingleQuadMesh(4.0, 0.0, 0.0, 6.0, 0.0, 2.0);
            vcMesh.VertexColors.SetColor(0, Color.FromArgb(255, 255, 0, 0));
            vcMesh.VertexColors.SetColor(1, Color.FromArgb(255, 0, 255, 0));
            vcMesh.VertexColors.SetColor(2, Color.FromArgb(255, 0, 0, 255));
            vcMesh.VertexColors.SetColor(3, Color.FromArgb(255, 255, 255, 0));
            doc.Objects.AddMesh(vcMesh, new ObjectAttributes { LayerIndex = vcLayer });

            Assert.True(doc.Write(in3dm, 7));
        }

        SceneExtractReport report = Rhino3dmSceneExtractor.ExtractToGlb(in3dm, outGlb);
        Assert.True(report.Ok);
        Assert.Equal(2, report.MeshCount);

        byte[] glb = File.ReadAllBytes(outGlb);
        uint jsonLen = BinaryPrimitives.ReadUInt32LittleEndian(glb.AsSpan(12, 4));
        int binDataOffset = 20 + (int)jsonLen + 8;
        string jsonText = Encoding.UTF8.GetString(glb, 20, (int)jsonLen).TrimEnd(' ');
        using JsonDocument docJson = JsonDocument.Parse(jsonText);
        JsonElement root = docJson.RootElement;

        var materials = root.GetProperty("materials").EnumerateArray().ToList();
        JsonElement copperMat = materials.Single(m => m.GetProperty("name").GetString() == "PbrGlass_mat");
        Assert.Equal("BLEND", copperMat.GetProperty("alphaMode").GetString());
        var pbrFactor = copperMat.GetProperty("pbrMetallicRoughness").GetProperty("baseColorFactor");
        Assert.InRange(pbrFactor[0].GetDouble(), 0.70, 0.74); // sRGB 220 -> linear ~0.716
        Assert.InRange(pbrFactor[3].GetDouble(), 0.59, 0.61); // Opacity 0.60
        Assert.InRange(copperMat.GetProperty("pbrMetallicRoughness").GetProperty("metallicFactor").GetDouble(), 0.84, 0.86);
        Assert.InRange(copperMat.GetProperty("pbrMetallicRoughness").GetProperty("roughnessFactor").GetDouble(), 0.24, 0.26);

        var meshes = root.GetProperty("meshes").EnumerateArray().ToList();
        JsonElement vcGlMesh = meshes.Single(m => m.GetProperty("name").GetString() == "VertexColored");
        JsonElement vcAttrsJson = vcGlMesh.GetProperty("primitives")[0].GetProperty("attributes");
        Assert.True(vcAttrsJson.TryGetProperty("COLOR_0", out JsonElement colorAccIdxJson));
        int colorAccIdx = colorAccIdxJson.GetInt32();

        JsonElement colorAcc = root.GetProperty("accessors")[colorAccIdx];
        Assert.Equal("VEC4", colorAcc.GetProperty("type").GetString());
        Assert.Equal(6, colorAcc.GetProperty("count").GetInt32());
        int colorBvIdx = colorAcc.GetProperty("bufferView").GetInt32();
        int colorByteOffset = root.GetProperty("bufferViews")[colorBvIdx].GetProperty("byteOffset").GetInt32();
        float firstR = BinaryPrimitives.ReadSingleLittleEndian(glb.AsSpan(binDataOffset + colorByteOffset, 4));
        float firstG = BinaryPrimitives.ReadSingleLittleEndian(glb.AsSpan(binDataOffset + colorByteOffset + 4, 4));
        float firstB = BinaryPrimitives.ReadSingleLittleEndian(glb.AsSpan(binDataOffset + colorByteOffset + 8, 4));
        Assert.InRange(firstR, 0.99f, 1.01f);
        Assert.InRange(firstG, 0.0f, 0.01f);
        Assert.InRange(firstB, 0.0f, 0.01f);
    }
}
