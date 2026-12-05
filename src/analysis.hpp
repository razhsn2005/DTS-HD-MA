#pragma once
#include "tables.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <numbers>

namespace dtsenc {
// Adjoint of the perfect-reconstruction synthesis bank (C.2.5 / D.8).
// A 15-block delay makes the adjoint causal. Normalization is the measured
// column energy of the specified synthesis operator, not a fitted audio gain.
struct AnalysisKernel {
    double fir[32][512]{};
    AnalysisKernel() {
        double mod[32][32]{};
        for (unsigned band=0; band<32; ++band) {
            double v[32]{}; v[band]=1;
            for (unsigned k=0; k<16; ++k) {
                double a=0,b=0;
                for (unsigned i=0; i<16; ++i) {
                    a+=(v[2*i]+v[2*i+1])*std::cos((2*i+1)*(2*k+1)*std::numbers::pi/64);
                    b+=(v[2*i]+(i?v[2*i-1]:0))*std::cos(i*(2*k+1)*std::numbers::pi/32);
                }
                mod[k][band]=.125/std::cos((2*k+1)*std::numbers::pi/128)*(a+b);
                mod[31-k][band]=-.125/std::sin((2*k+1)*std::numbers::pi/128)*(a-b);
            }
        }
        double energy=0;
        for (unsigned band=0; band<32; ++band)
            for (unsigned t=0; t<16; ++t)
                for (unsigned i=0; i<32; ++i) {
                    double v=t%2 ? -mod[i][band]-mod[31-i][band] : mod[i][band]-mod[31-i][band];
                    v*=tables::qmf[t*32+i]*128*std::numbers::sqrt2;
                    fir[band][t*32+i]=v;
                    energy+=v*v/32;
                }
        for (auto& band:fir) for (auto& v:band) v/=energy;
    }
};
class Analysis {
    std::array<double,512> history_{};
public:
    std::array<double,32> process(const std::array<double,32>& pcm) {
        static const AnalysisKernel kernel;
        std::move(history_.begin()+32,history_.end(),history_.begin());
        std::copy(pcm.begin(),pcm.end(),history_.end()-32);
        std::array<double,32> result{};
        for (unsigned band=0; band<32; ++band)
            for (unsigned i=0; i<512; ++i) result[band]+=kernel.fir[band][i]*history_[i];
        return result;
    }
};
class LfeAnalysis {
    // Align the 64x adjoint's 448-sample delay with primary audio's 480.
    std::array<double,544> history_{};
public:
    double process(const std::array<double,64>& pcm) {
        std::move(history_.begin()+64,history_.end(),history_.begin());
        std::copy(pcm.begin(),pcm.end(),history_.end()-64);
        double value=0,dc=0;
        for (unsigned i=0;i<512;++i) { value+=tables::lfe64[i]*history_[i]; dc+=tables::lfe64[i]; }
        return value/dc;
    }
};
}
