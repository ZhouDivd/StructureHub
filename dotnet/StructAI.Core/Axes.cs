namespace StructAI.Core;

/// <summary>
/// CSI-convention frame local axes computation matching Python <c>structai.usm.axes</c>.
/// </summary>
public static class LocalAxesCalculator
{
    public static LocalAxes ComputeCsiAxes(
        IReadOnlyList<double> p1,
        IReadOnlyList<double> p2,
        double betaDeg = 0.0)
    {
        if (p1.Count != 3 || p2.Count != 3)
        {
            throw new ArgumentException("Endpoints p1 and p2 must each have 3 coordinates.");
        }

        double dx = p2[0] - p1[0];
        double dy = p2[1] - p1[1];
        double dz = p2[2] - p1[2];

        double length = Math.Sqrt(dx * dx + dy * dy + dz * dz);
        if (length < 1.0e-9)
        {
            throw new ArgumentException("Zero-length member cannot define local axes.");
        }

        double e1x = dx / length;
        double e1y = dy / length;
        double e1z = dz / length;

        double horiz = Math.Sqrt(e1x * e1x + e1y * e1y);
        double e20x, e20y, e20z;

        if (horiz < 1.0e-6)
        {
            e20x = e1z >= 0.0 ? 1.0 : -1.0;
            e20y = 0.0;
            e20z = 0.0;
        }
        else
        {
            // Project global Z (0, 0, 1) onto plane normal to e1:
            // proj = Z - (Z . e1) * e1 = (-e1z * e1x, -e1z * e1y, 1 - e1z * e1z)
            double px = -e1z * e1x;
            double py = -e1z * e1y;
            double pz = 1.0 - e1z * e1z;
            double pNorm = Math.Sqrt(px * px + py * py + pz * pz);
            e20x = px / pNorm;
            e20y = py / pNorm;
            e20z = pz / pNorm;
        }

        // e3_0 = e1 x e2_0
        double e30x = e1y * e20z - e1z * e20y;
        double e30y = e1z * e20x - e1x * e20z;
        double e30z = e1x * e20y - e1y * e20x;
        double e30Norm = Math.Sqrt(e30x * e30x + e30y * e30y + e30z * e30z);
        e30x /= e30Norm;
        e30y /= e30Norm;
        e30z /= e30Norm;

        double e2x, e2y, e2z;
        double e3x, e3y, e3z;

        if (Math.Abs(betaDeg) > 1.0e-12)
        {
            double rad = betaDeg * (Math.PI / 180.0);
            double c = Math.Cos(rad);
            double s = Math.Sin(rad);
            e2x = c * e20x + s * e30x;
            e2y = c * e20y + s * e30y;
            e2z = c * e20z + s * e30z;
            e3x = -s * e20x + c * e30x;
            e3y = -s * e20y + c * e30y;
            e3z = -s * e20z + c * e30z;
        }
        else
        {
            e2x = e20x;
            e2y = e20y;
            e2z = e20z;
            e3x = e30x;
            e3y = e30y;
            e3z = e30z;
        }

        return new LocalAxes
        {
            E1 = new[] { e1x, e1y, e1z },
            E2 = new[] { e2x, e2y, e2z },
            E3 = new[] { e3x, e3y, e3z },
        };
    }
}
