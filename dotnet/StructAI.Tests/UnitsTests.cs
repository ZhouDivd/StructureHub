using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class UnitsTests
{
    [Fact]
    public void ForceAndLengthConversionsRoundTrip()
    {
        Assert.Equal(25_000.0, UnitConverter.KnToN(25.0), precision: 9);
        Assert.Equal(25.0, UnitConverter.NToKn(25_000.0), precision: 9);
        Assert.Equal(3_600.0, UnitConverter.MToMm(3.6), precision: 9);
        Assert.Equal(3.6, UnitConverter.MmToM(3_600.0), precision: 9);
    }

    [Fact]
    public void MomentConversionsRoundTrip()
    {
        Assert.Equal(120.0e6, UnitConverter.KnmToNmm(120.0), precision: 3);
        Assert.Equal(120.0, UnitConverter.NmmToKnm(120.0e6), precision: 9);
    }

    [Fact]
    public void StressConversionsConvertKpaAndMpa()
    {
        // C30 modulus: 3.0e7 kPa = 30,000 MPa
        Assert.Equal(30_000.0, UnitConverter.KpaToMpa(3.0e7), precision: 9);
        Assert.Equal(3.0e7, UnitConverter.MpaToKpa(30_000.0), precision: 3);
    }

    [Fact]
    public void DensityConversionConcreteC30RoundTrips()
    {
        double tMm3 = UnitConverter.GammaKnm3ToTonneMm3(25.0);
        double expected = (25.0 / 9.80665) * 1.0e-9;
        Assert.Equal(expected, tMm3, precision: 15);
        Assert.Equal(25.0, UnitConverter.TonneMm3ToGammaKnm3(tMm3), precision: 9);
    }

    [Fact]
    public void DensityConversionSteelRoundTrips()
    {
        double tMm3 = UnitConverter.GammaKnm3ToTonneMm3(78.5);
        Assert.Equal(78.5, UnitConverter.TonneMm3ToGammaKnm3(tMm3), precision: 9);
    }
}
