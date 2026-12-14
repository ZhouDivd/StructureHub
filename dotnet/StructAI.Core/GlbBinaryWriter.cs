using System.Buffers.Binary;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;

namespace StructAI.Core;

/// <summary>
/// A batched, non-indexed triangle mesh group to be written into a glTF 2.0 binary (.glb) file.
/// Coordinates must be in glTF right-handed Y-up meters.
/// </summary>
public sealed class GlbMeshGroup
{
    public string Name { get; set; } = "mesh";

    /// <summary>
    /// Flat XYZ float array in glTF Y-up meters (length = 3 * vertexCount, multiple of 9).
    /// </summary>
    public float[] Positions { get; set; } = Array.Empty<float>();

    /// <summary>
    /// Flat XYZ unit normal float array matching <see cref="Positions"/>.
    /// </summary>
    public float[] Normals { get; set; } = Array.Empty<float>();

    /// <summary>
    /// Optional flat linear RGBA float array (length = 4 * vertexCount) for glTF COLOR_0 vertex colors.
    /// </summary>
    public float[]? Colors { get; set; }

    /// <summary>
    /// 4-element linear RGBA base color factor in [0, 1].
    /// </summary>
    public float[] BaseColorRgbaLinear { get; set; } = [0.60382736f, 0.6653873f, 0.7529422f, 1.0f];

    public float Metallic { get; set; } = 0.05f;

    public float Roughness { get; set; } = 0.72f;

    public bool DoubleSided { get; set; } = true;
}

/// <summary>
/// Pure C# glTF 2.0 binary (.glb) writer with Rhino Z-up to glTF Y-up conversion helpers.
/// </summary>
public static class GlbBinaryWriter
{
    public const uint GlbMagic = 0x46546C67u;      // "glTF"
    public const uint GlbVersion = 2u;
    public const uint JsonChunkType = 0x4E4F534Au; // "JSON"
    public const uint BinChunkType = 0x004E4942u;  // "BIN\0"

    private const int ComponentTypeFloat = 5126;
    private const int TargetArrayBuffer = 34962;
    private const int PrimitiveModeTriangles = 4;

    /// <summary>
    /// Converts a Rhino Z-up coordinate in document units to glTF right-handed Y-up meters:
    /// (x, y, z) * s -> (x * s, z * s, -y * s).
    /// This transform is a proper rotation (det = +1) and preserves right-handed triangle winding.
    /// </summary>
    public static (float X, float Y, float Z) RhinoToGltfPosition(double x, double y, double z, double unitScaleToM)
    {
        float gx = (float)(x * unitScaleToM);
        float gy = (float)(z * unitScaleToM);
        float gz = (float)(-y * unitScaleToM);
        return (
            gx == 0.0f ? 0.0f : gx,
            gy == 0.0f ? 0.0f : gy,
            gz == 0.0f ? 0.0f : gz);
    }

    /// <summary>
    /// Converts a Rhino Z-up direction/normal vector to a normalized glTF Y-up direction vector.
    /// </summary>
    public static bool TryRhinoToGltfNormal(double nx, double ny, double nz, out float gx, out float gy, out float gz)
    {
        double tx = nx;
        double ty = nz;
        double tz = -ny;
        double lenSq = tx * tx + ty * ty + tz * tz;
        if (!double.IsFinite(lenSq) || lenSq < 1e-18)
        {
            gx = 0f;
            gy = 1f;
            gz = 0f;
            return false;
        }
        double invLen = 1.0 / Math.Sqrt(lenSq);
        gx = (float)(tx * invLen);
        gy = (float)(ty * invLen);
        gz = (float)(tz * invLen);
        return float.IsFinite(gx) && float.IsFinite(gy) && float.IsFinite(gz);
    }

    /// <summary>
    /// Computes the outward unit normal from right-handed triangle winding: normalize(cross(v1 - v0, v2 - v0)).
    /// </summary>
    public static bool TryComputeTriangleNormal(
        float x0, float y0, float z0,
        float x1, float y1, float z1,
        float x2, float y2, float z2,
        out float nx, out float ny, out float nz)
    {
        double e1x = x1 - x0;
        double e1y = y1 - y0;
        double e1z = z1 - z0;
        double e2x = x2 - x0;
        double e2y = y2 - y0;
        double e2z = z2 - z0;

        double cx = e1y * e2z - e1z * e2y;
        double cy = e1z * e2x - e1x * e2z;
        double cz = e1x * e2y - e1y * e2x;

        double lenSq = cx * cx + cy * cy + cz * cz;
        if (!double.IsFinite(lenSq) || lenSq < 1e-24)
        {
            nx = 0f;
            ny = 1f;
            nz = 0f;
            return false;
        }

        double invLen = 1.0 / Math.Sqrt(lenSq);
        nx = (float)(cx * invLen);
        ny = (float)(cy * invLen);
        nz = (float)(cz * invLen);
        return float.IsFinite(nx) && float.IsFinite(ny) && float.IsFinite(nz);
    }

    /// <summary>
    /// Converts a single 8-bit sRGB channel (0..255) into linear light space [0..1].
    /// </summary>
    public static float SrgbChannelToLinear(byte channel)
    {
        double c = channel / 255.0;
        double linear = c <= 0.04045
            ? c / 12.92
            : Math.Pow((c + 0.055) / 1.055, 2.4);
        return (float)Math.Clamp(linear, 0.0, 1.0);
    }

    /// <summary>
    /// Converts 8-bit sRGB color + linear alpha into a 4-float glTF baseColorFactor.
    /// </summary>
    public static float[] SrgbToLinearRgba(byte r, byte g, byte b, float alpha = 1.0f)
    {
        return
        [
            SrgbChannelToLinear(r),
            SrgbChannelToLinear(g),
            SrgbChannelToLinear(b),
            Math.Clamp(alpha, 0.0f, 1.0f),
        ];
    }

    /// <summary>
    /// Writes a glTF 2.0 binary (.glb) file to <paramref name="outputPath"/>.
    /// </summary>
    public static void WriteGlb(
        string outputPath,
        IReadOnlyList<GlbMeshGroup> groups,
        out double[]? boundsMin,
        out double[]? boundsMax)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(outputPath);

        byte[] glbBytes = BuildGlbBytes(groups, out boundsMin, out boundsMax);
        string? parentDir = Path.GetDirectoryName(Path.GetFullPath(outputPath));
        if (!string.IsNullOrEmpty(parentDir))
        {
            Directory.CreateDirectory(parentDir);
        }
        File.WriteAllBytes(outputPath, glbBytes);
    }

    /// <summary>
    /// Serializes one or more <see cref="GlbMeshGroup"/> batches into a complete glTF 2.0 binary (.glb) payload.
    /// </summary>
    public static byte[] BuildGlbBytes(
        IReadOnlyList<GlbMeshGroup> groups,
        out double[]? boundsMin,
        out double[]? boundsMax)
    {
        ArgumentNullException.ThrowIfNull(groups);

        var validGroups = new List<PreparedGroup>(groups.Count);
        float sceneMinX = float.PositiveInfinity;
        float sceneMinY = float.PositiveInfinity;
        float sceneMinZ = float.PositiveInfinity;
        float sceneMaxX = float.NegativeInfinity;
        float sceneMaxY = float.NegativeInfinity;
        float sceneMaxZ = float.NegativeInfinity;

        using var binStream = new MemoryStream();
        using var binWriter = new BinaryWriter(binStream, Encoding.UTF8, leaveOpen: true);

        foreach (GlbMeshGroup group in groups)
        {
            if (group == null || group.Positions == null || group.Positions.Length == 0)
            {
                continue;
            }
            if (group.Positions.Length % 9 != 0)
            {
                throw new ArgumentException(
                    $"GlbMeshGroup '{group.Name}' Positions length ({group.Positions.Length}) must be a multiple of 9 (non-indexed triangles).");
            }
            if (group.Normals == null || group.Normals.Length != group.Positions.Length)
            {
                throw new ArgumentException(
                    $"GlbMeshGroup '{group.Name}' Normals length must match Positions length ({group.Positions.Length}).");
            }

            int vertexCount = group.Positions.Length / 3;
            float minX = float.PositiveInfinity;
            float minY = float.PositiveInfinity;
            float minZ = float.PositiveInfinity;
            float maxX = float.NegativeInfinity;
            float maxY = float.NegativeInfinity;
            float maxZ = float.NegativeInfinity;

            int posByteOffset = (int)binStream.Position;
            for (int i = 0; i < group.Positions.Length; i += 3)
            {
                float x = SanitizeFinite(group.Positions[i]);
                float y = SanitizeFinite(group.Positions[i + 1]);
                float z = SanitizeFinite(group.Positions[i + 2]);

                if (x < minX) minX = x;
                if (y < minY) minY = y;
                if (z < minZ) minZ = z;
                if (x > maxX) maxX = x;
                if (y > maxY) maxY = y;
                if (z > maxZ) maxZ = z;

                binWriter.Write(x);
                binWriter.Write(y);
                binWriter.Write(z);
            }
            int posByteLength = (int)binStream.Position - posByteOffset;

            int normByteOffset = (int)binStream.Position;
            for (int i = 0; i < group.Normals.Length; i += 3)
            {
                float nx = SanitizeFinite(group.Normals[i]);
                float ny = SanitizeFinite(group.Normals[i + 1]);
                float nz = SanitizeFinite(group.Normals[i + 2]);
                float lenSq = nx * nx + ny * ny + nz * nz;
                if (lenSq < 1e-12f)
                {
                    nx = 0f;
                    ny = 1f;
                    nz = 0f;
                }
                else if (Math.Abs(lenSq - 1.0f) > 1e-4f)
                {
                    float inv = 1.0f / MathF.Sqrt(lenSq);
                    nx *= inv;
                    ny *= inv;
                    nz *= inv;
                }
                binWriter.Write(nx);
                binWriter.Write(ny);
                binWriter.Write(nz);
            }
            int normByteLength = (int)binStream.Position - normByteOffset;

            int? colorByteOffset = null;
            int colorByteLength = 0;
            if (group.Colors != null && group.Colors.Length == vertexCount * 4)
            {
                colorByteOffset = (int)binStream.Position;
                for (int i = 0; i < group.Colors.Length; i++)
                {
                    binWriter.Write(Math.Clamp(SanitizeFinite(group.Colors[i], 1.0f), 0.0f, 1.0f));
                }
                colorByteLength = (int)binStream.Position - colorByteOffset.Value;
            }

            if (minX < sceneMinX) sceneMinX = minX;
            if (minY < sceneMinY) sceneMinY = minY;
            if (minZ < sceneMinZ) sceneMinZ = minZ;
            if (maxX > sceneMaxX) sceneMaxX = maxX;
            if (maxY > sceneMaxY) sceneMaxY = maxY;
            if (maxZ > sceneMaxZ) sceneMaxZ = maxZ;

            float[] rgba = NormalizeRgba(group.BaseColorRgbaLinear);
            validGroups.Add(new PreparedGroup(
                Name: string.IsNullOrWhiteSpace(group.Name) ? $"mesh_{validGroups.Count}" : group.Name,
                VertexCount: vertexCount,
                PosByteOffset: posByteOffset,
                PosByteLength: posByteLength,
                NormByteOffset: normByteOffset,
                NormByteLength: normByteLength,
                ColorByteOffset: colorByteOffset,
                ColorByteLength: colorByteLength,
                Min: [minX, minY, minZ],
                Max: [maxX, maxY, maxZ],
                BaseColorRgbaLinear: rgba,
                Metallic: Math.Clamp(SanitizeFinite(group.Metallic, 0.05f), 0.0f, 1.0f),
                Roughness: Math.Clamp(SanitizeFinite(group.Roughness, 0.72f), 0.0f, 1.0f),
                DoubleSided: group.DoubleSided));
        }

        if (validGroups.Count == 0)
        {
            throw new InvalidOperationException("Cannot write GLB: no non-empty mesh groups were provided.");
        }

        binWriter.Flush();
        int rawBinLength = (int)binStream.Length;
        int binPadding = (4 - (rawBinLength % 4)) % 4;
        for (int i = 0; i < binPadding; i++)
        {
            binStream.WriteByte(0x00);
        }
        byte[] binChunkBytes = binStream.ToArray();

        byte[] rawJsonBytes = BuildGltfJson(validGroups, rawBinLength);
        int jsonPadding = (4 - (rawJsonBytes.Length % 4)) % 4;
        byte[] jsonChunkBytes = new byte[rawJsonBytes.Length + jsonPadding];
        Buffer.BlockCopy(rawJsonBytes, 0, jsonChunkBytes, 0, rawJsonBytes.Length);
        for (int i = rawJsonBytes.Length; i < jsonChunkBytes.Length; i++)
        {
            jsonChunkBytes[i] = 0x20; // ASCII space padding required by glTF 2.0 spec
        }

        uint totalLength = checked((uint)(12 + 8 + jsonChunkBytes.Length + 8 + binChunkBytes.Length));
        byte[] glb = new byte[totalLength];
        Span<byte> span = glb.AsSpan();

        // 12-byte GLB header
        BinaryPrimitives.WriteUInt32LittleEndian(span[0..4], GlbMagic);
        BinaryPrimitives.WriteUInt32LittleEndian(span[4..8], GlbVersion);
        BinaryPrimitives.WriteUInt32LittleEndian(span[8..12], totalLength);

        // JSON chunk
        int offset = 12;
        BinaryPrimitives.WriteUInt32LittleEndian(span[offset..(offset + 4)], (uint)jsonChunkBytes.Length);
        BinaryPrimitives.WriteUInt32LittleEndian(span[(offset + 4)..(offset + 8)], JsonChunkType);
        offset += 8;
        jsonChunkBytes.CopyTo(span[offset..(offset + jsonChunkBytes.Length)]);
        offset += jsonChunkBytes.Length;

        // BIN chunk
        BinaryPrimitives.WriteUInt32LittleEndian(span[offset..(offset + 4)], (uint)binChunkBytes.Length);
        BinaryPrimitives.WriteUInt32LittleEndian(span[(offset + 4)..(offset + 8)], BinChunkType);
        offset += 8;
        binChunkBytes.CopyTo(span[offset..(offset + binChunkBytes.Length)]);

        boundsMin = [CleanZero(Math.Round(sceneMinX, 6)), CleanZero(Math.Round(sceneMinY, 6)), CleanZero(Math.Round(sceneMinZ, 6))];
        boundsMax = [CleanZero(Math.Round(sceneMaxX, 6)), CleanZero(Math.Round(sceneMaxY, 6)), CleanZero(Math.Round(sceneMaxZ, 6))];
        return glb;
    }

    private static double CleanZero(double v) => v == 0.0 ? 0.0 : v;

    private static byte[] BuildGltfJson(IReadOnlyList<PreparedGroup> groups, int binByteLength)
    {
        using var ms = new MemoryStream();
        using var writer = new Utf8JsonWriter(ms, new JsonWriterOptions
        {
            Indented = false,
            Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
        });

        writer.WriteStartObject();

        // asset
        writer.WriteStartObject("asset");
        writer.WriteString("version", "2.0");
        writer.WriteString("generator", "StructAI-Hub GlbBinaryWriter");
        writer.WriteEndObject();

        // scene & scenes
        writer.WriteNumber("scene", 0);
        writer.WriteStartArray("scenes");
        writer.WriteStartObject();
        writer.WriteStartArray("nodes");
        for (int i = 0; i < groups.Count; i++)
        {
            writer.WriteNumberValue(i);
        }
        writer.WriteEndArray();
        writer.WriteEndObject();
        writer.WriteEndArray();

        // nodes
        writer.WriteStartArray("nodes");
        for (int i = 0; i < groups.Count; i++)
        {
            writer.WriteStartObject();
            writer.WriteString("name", groups[i].Name);
            writer.WriteNumber("mesh", i);
            writer.WriteEndObject();
        }
        writer.WriteEndArray();

        int[] posAccessorByGroup = new int[groups.Count];
        int[] normAccessorByGroup = new int[groups.Count];
        int[] colorAccessorByGroup = new int[groups.Count];
        int nextViewIdx = 0;
        for (int i = 0; i < groups.Count; i++)
        {
            posAccessorByGroup[i] = nextViewIdx++;
            normAccessorByGroup[i] = nextViewIdx++;
            colorAccessorByGroup[i] = groups[i].ColorByteOffset.HasValue ? nextViewIdx++ : -1;
        }

        // meshes
        writer.WriteStartArray("meshes");
        for (int i = 0; i < groups.Count; i++)
        {
            int posAccessor = posAccessorByGroup[i];
            int normAccessor = normAccessorByGroup[i];
            int colorAccessor = colorAccessorByGroup[i];

            writer.WriteStartObject();
            writer.WriteString("name", groups[i].Name);
            writer.WriteStartArray("primitives");
            writer.WriteStartObject();
            writer.WriteStartObject("attributes");
            writer.WriteNumber("POSITION", posAccessor);
            writer.WriteNumber("NORMAL", normAccessor);
            if (colorAccessor >= 0)
            {
                writer.WriteNumber("COLOR_0", colorAccessor);
            }
            writer.WriteEndObject();
            writer.WriteNumber("material", i);
            writer.WriteNumber("mode", PrimitiveModeTriangles);
            writer.WriteEndObject();
            writer.WriteEndArray();
            writer.WriteEndObject();
        }
        writer.WriteEndArray();

        // materials
        writer.WriteStartArray("materials");
        for (int i = 0; i < groups.Count; i++)
        {
            PreparedGroup g = groups[i];
            string alphaMode = g.BaseColorRgbaLinear[3] < 0.99f ? "BLEND" : "OPAQUE";

            writer.WriteStartObject();
            writer.WriteString("name", g.Name + "_mat");
            writer.WriteStartObject("pbrMetallicRoughness");
            writer.WriteStartArray("baseColorFactor");
            writer.WriteNumberValue(g.BaseColorRgbaLinear[0]);
            writer.WriteNumberValue(g.BaseColorRgbaLinear[1]);
            writer.WriteNumberValue(g.BaseColorRgbaLinear[2]);
            writer.WriteNumberValue(g.BaseColorRgbaLinear[3]);
            writer.WriteEndArray();
            writer.WriteNumber("metallicFactor", g.Metallic);
            writer.WriteNumber("roughnessFactor", g.Roughness);
            writer.WriteEndObject();
            writer.WriteBoolean("doubleSided", g.DoubleSided);
            writer.WriteString("alphaMode", alphaMode);
            writer.WriteEndObject();
        }
        writer.WriteEndArray();

        // buffers
        writer.WriteStartArray("buffers");
        writer.WriteStartObject();
        writer.WriteNumber("byteLength", binByteLength);
        writer.WriteEndObject();
        writer.WriteEndArray();

        // bufferViews
        writer.WriteStartArray("bufferViews");
        for (int i = 0; i < groups.Count; i++)
        {
            PreparedGroup g = groups[i];

            // POSITION view
            writer.WriteStartObject();
            writer.WriteNumber("buffer", 0);
            writer.WriteNumber("byteOffset", g.PosByteOffset);
            writer.WriteNumber("byteLength", g.PosByteLength);
            writer.WriteNumber("target", TargetArrayBuffer);
            writer.WriteEndObject();

            // NORMAL view
            writer.WriteStartObject();
            writer.WriteNumber("buffer", 0);
            writer.WriteNumber("byteOffset", g.NormByteOffset);
            writer.WriteNumber("byteLength", g.NormByteLength);
            writer.WriteNumber("target", TargetArrayBuffer);
            writer.WriteEndObject();

            // Optional COLOR_0 view
            if (g.ColorByteOffset.HasValue)
            {
                writer.WriteStartObject();
                writer.WriteNumber("buffer", 0);
                writer.WriteNumber("byteOffset", g.ColorByteOffset.Value);
                writer.WriteNumber("byteLength", g.ColorByteLength);
                writer.WriteNumber("target", TargetArrayBuffer);
                writer.WriteEndObject();
            }
        }
        writer.WriteEndArray();

        // accessors
        writer.WriteStartArray("accessors");
        for (int i = 0; i < groups.Count; i++)
        {
            PreparedGroup g = groups[i];
            int posView = posAccessorByGroup[i];
            int normView = normAccessorByGroup[i];
            int colorView = colorAccessorByGroup[i];

            // POSITION accessor (min & max required by glTF 2.0 spec)
            writer.WriteStartObject();
            writer.WriteNumber("bufferView", posView);
            writer.WriteNumber("byteOffset", 0);
            writer.WriteNumber("componentType", ComponentTypeFloat);
            writer.WriteNumber("count", g.VertexCount);
            writer.WriteString("type", "VEC3");
            writer.WriteStartArray("min");
            writer.WriteNumberValue(g.Min[0]);
            writer.WriteNumberValue(g.Min[1]);
            writer.WriteNumberValue(g.Min[2]);
            writer.WriteEndArray();
            writer.WriteStartArray("max");
            writer.WriteNumberValue(g.Max[0]);
            writer.WriteNumberValue(g.Max[1]);
            writer.WriteNumberValue(g.Max[2]);
            writer.WriteEndArray();
            writer.WriteEndObject();

            // NORMAL accessor
            writer.WriteStartObject();
            writer.WriteNumber("bufferView", normView);
            writer.WriteNumber("byteOffset", 0);
            writer.WriteNumber("componentType", ComponentTypeFloat);
            writer.WriteNumber("count", g.VertexCount);
            writer.WriteString("type", "VEC3");
            writer.WriteEndObject();

            // Optional COLOR_0 accessor
            if (colorView >= 0)
            {
                writer.WriteStartObject();
                writer.WriteNumber("bufferView", colorView);
                writer.WriteNumber("byteOffset", 0);
                writer.WriteNumber("componentType", ComponentTypeFloat);
                writer.WriteNumber("count", g.VertexCount);
                writer.WriteString("type", "VEC4");
                writer.WriteEndObject();
            }
        }
        writer.WriteEndArray();

        writer.WriteEndObject();
        writer.Flush();
        return ms.ToArray();
    }

    private static float SanitizeFinite(float v, float fallback = 0.0f)
    {
        return float.IsFinite(v) ? v : fallback;
    }

    private static float[] NormalizeRgba(float[]? rgba)
    {
        if (rgba == null || rgba.Length < 4)
        {
            return SrgbToLinearRgba(203, 213, 225, 1.0f);
        }
        return
        [
            Math.Clamp(SanitizeFinite(rgba[0], 0.6f), 0.0f, 1.0f),
            Math.Clamp(SanitizeFinite(rgba[1], 0.65f), 0.0f, 1.0f),
            Math.Clamp(SanitizeFinite(rgba[2], 0.72f), 0.0f, 1.0f),
            Math.Clamp(SanitizeFinite(rgba[3], 1.0f), 0.0f, 1.0f),
        ];
    }

    private sealed record PreparedGroup(
        string Name,
        int VertexCount,
        int PosByteOffset,
        int PosByteLength,
        int NormByteOffset,
        int NormByteLength,
        int? ColorByteOffset,
        int ColorByteLength,
        float[] Min,
        float[] Max,
        float[] BaseColorRgbaLinear,
        float Metallic,
        float Roughness,
        bool DoubleSided);
}
