namespace StructAI.Core;

/// <summary>
/// Unit conversions between USM internal units (kN-m-C) and Abaqus (N-mm-MPa).
/// </summary>
public static class UnitConverter
{
    public const double StandardGravity = 9.80665;

    public static double KnToN(double valueKn) => valueKn * 1000.0;

    public static double NToKn(double valueN) => valueN / 1000.0;

    public static double MToMm(double valueM) => valueM * 1000.0;

    public static double MmToM(double valueMm) => valueMm / 1000.0;

    public static double KnmToNmm(double valueKnm) => valueKnm * 1.0e6;

    public static double NmmToKnm(double valueNmm) => valueNmm / 1.0e6;

    public static double KpaToMpa(double valueKpa) => valueKpa * 1.0e-3;

    public static double MpaToKpa(double valueMpa) => valueMpa * 1000.0;

    /// <summary>
    /// Convert unit weight (kN/m^3) to Abaqus mass density (tonne/mm^3).
    /// </summary>
    public static double GammaKnm3ToTonneMm3(double gammaKnm3, double g = StandardGravity)
        => (gammaKnm3 / g) * 1.0e-9;

    /// <summary>
    /// Convert Abaqus mass density (tonne/mm^3) to unit weight (kN/m^3).
    /// </summary>
    public static double TonneMm3ToGammaKnm3(double densityTonneMm3, double g = StandardGravity)
        => densityTonneMm3 * 1.0e9 * g;
}
