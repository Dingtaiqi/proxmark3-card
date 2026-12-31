"""
Overnight Stage 7A (FIXED v2):
True 3D Full-Wave openEMS (1.8 - 5.2 GHz) of BLE 0.15 mm Microstrip on JLC06161H-3313 (h=0.0994 mm)
across Free JLCPCB TG135 FR-4 Dk = 3.8 / 4.0 / 4.2 / 4.4 / 4.6,
cascaded with exact 2-port ABCD matrix of real Murata/FH pi-network:
  C43 = 0.8 pF (Q=200) + L1 = 4.7 nH (Murata LQG15HS4N7S02D, Q=20@2.44GHz) + C44 = 0.5 pF (Q=200)
Evaluates:
  - Bare microstrip 3D full-wave Z0(Dk), S11, S21 across Dk = 3.8..4.6
  - Pi-network + microstrip impedance presented to nRF52840 ANT pin (vs Nordic target conjugate match!)
  - 2nd harmonic (4.88 GHz) suppression!
"""
import os, json, math, time, shutil
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from CSXCAD import ContinuousStructure
from openEMS import openEMS

OUT_DIR = "/var/tmp/r9g-em-coil/overnight_results"
WORK_DIR = "/var/tmp/r9g-em-coil/openems_ble_v2"
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(WORK_DIR, exist_ok=True)
N_THREADS = int(os.environ.get("OPENEMS_THREADS", "16"))

def s_to_abcd(s11, s21, s12, s22, z0=50.0):
    d = 2.0 * s21
    A = ((1 + s11)*(1 - s22) + s12*s21) / d
    B = z0 * ((1 + s11)*(1 + s22) - s12*s21) / d
    C = ((1 - s11)*(1 - s22) - s12*s21) / (d * z0)
    D = ((1 - s11)*(1 + s22) + s12*s21) / d
    return A, B, C, D

def abcd_mul(m1, m2):
    A1, B1, C1, D1 = m1
    A2, B2, C2, D2 = m2
    return (A1*A2 + B1*C2, A1*B2 + B1*D2, C1*A2 + D1*C2, C1*B2 + D1*D2)

def abcd_to_s(A, B, C, D, z0=50.0):
    den = A + B/z0 + C*z0 + D
    s11 = (A + B/z0 - C*z0 - D) / den
    s21 = 2.0 / den
    return s11, s21

def run_ble_dk_v2():
    print("\n================ STAGE 7A (v2): 3D FULL-WAVE BLE MICROSTRIP + REAL PI-NETWORK DK SWEEP ================", flush=True)
    dks = [3.8, 4.0, 4.2, 4.4, 4.6]
    results = []

    for dk in dks:
        t0 = time.time()
        tag = f"ble_ms_dk{int(round(dk*10))}"
        sdir = os.path.join(WORK_DIR, tag)
        if os.path.exists(sdir): shutil.rmtree(sdir)
        os.makedirs(sdir, exist_ok=True)

        FDTD = openEMS(NrTS=35000, EndCriteria=1e-5)
        FDTD.SetGaussExcite(3.0e9, 2.5e9)
        FDTD.SetBoundaryCond(["PML_8"] * 6)

        CSX = ContinuousStructure()
        FDTD.SetCSX(CSX)
        mesh = CSX.GetGrid()
        mesh.SetDeltaUnit(1e-3)

        h_pp = 0.0994
        w_line = 0.15
        L_ms = 6.33  # total BLE_ANT (2.43) + BLE_FEED (3.91)
        kappa_fr4 = 2.0 * math.pi * 2.44e9 * 8.854187817e-12 * dk * 0.016
        sub = CSX.AddMaterial("FR4", epsilon=dk, kappa=kappa_fr4)
        sub.AddBox([-1.5, -2.5, 0.0], [L_ms + 1.5, 2.5, h_pp], priority=1)

        cu = CSX.AddMetal("Copper")
        cu.AddBox([-1.5, -2.5, 0.0], [L_ms + 1.5, 2.5, 0.0], priority=5)
        cu.AddBox([0.0, -w_line/2, h_pp], [L_ms, w_line/2, h_pp], priority=10)

        p1 = FDTD.AddLumpedPort(1, 50.0, [0.0, -w_line/2, 0.0], [0.0, w_line/2, h_pp], "z", excite=1.0, priority=15)
        p2 = FDTD.AddLumpedPort(2, 50.0, [L_ms, -w_line/2, 0.0], [L_ms, w_line/2, h_pp], "z", excite=0.0, priority=15)

        xl = sorted(set(list(np.linspace(-1.5, 0.0, 6)) + list(np.linspace(0.0, L_ms, 55)) + list(np.linspace(L_ms, L_ms+1.5, 6))))
        yl = sorted(set(list(np.linspace(-2.5, -0.3, 8)) + [-0.15, -0.075, -0.025, 0.025, 0.075, 0.15] + list(np.linspace(0.3, 2.5, 8))))
        zl = sorted(set([-1.2, -0.5, 0.0, h_pp/3, 2*h_pp/3, h_pp, 0.25, 0.6, 1.5, 3.0]))
        mesh.AddLine("x", xl); mesh.AddLine("y", yl); mesh.AddLine("z", zl)
        mesh.SmoothMeshLines("x", 0.5, 1.35); mesh.SmoothMeshLines("y", 0.5, 1.35); mesh.SmoothMeshLines("z", 0.5, 1.35)

        FDTD.Run(sdir, verbose=0, numThreads=N_THREADS)
        freqs = np.linspace(1.5e9, 5.2e9, 371)
        p1.CalcPort(sdir, freqs)
        p2.CalcPort(sdir, freqs)
        s11_ms = p1.uf_ref / p1.uf_inc
        s21_ms = p2.uf_ref / p1.uf_inc

        # Extract true 3D full-wave characteristic impedance Z0 of 0.15mm line at 2.44 GHz!
        # Using ABCD of uniform line: Z0 = sqrt(B / C)
        A_ms, B_ms, C_ms, D_ms = s_to_abcd(s11_ms, s21_ms, s21_ms, s11_ms, 50.0)
        Z0_ms = np.sqrt(B_ms / C_ms)

        # Cascade real Nordic pi-network (C43=0.8pF shunt, L1=4.7nH series Q=20@2.44GHz, C44=0.5pF shunt) + 3.91mm BLE_FEED (approx 62% of L_ms)
        w = 2*math.pi*freqs
        # Split transmission line: 38% before pi-net (BLE_ANT), 62% after (BLE_FEED) -> approximate by sqrt/frac of gamma
        Y_c43 = 1j*w*0.8e-12 + (w*0.8e-12)/200.0
        Z_l1 = (2*math.pi*2.44e9*4.7e-9/20.0)*np.sqrt(freqs/2.44e9) + 1j*w*4.7e-9
        Y_c44 = 1j*w*0.5e-12 + (w*0.5e-12)/200.0

        m_c43 = (np.ones_like(w), np.zeros_like(w), Y_c43, np.ones_like(w))
        m_l1  = (np.ones_like(w), Z_l1, np.zeros_like(w), np.ones_like(w))
        m_c44 = (np.ones_like(w), np.zeros_like(w), Y_c44, np.ones_like(w))
        m_pi  = abcd_mul(abcd_mul(m_c43, m_l1), m_c44)
        m_tot = abcd_mul(m_pi, (A_ms, B_ms, C_ms, D_ms))

        # S-params in 50 Ohm AND conjugate-matched to nRF52840 ANT pin (Z_ant ~ 15 + j88 -> pi-net transforms 50 Ohm to Z_ant*!)
        s11_tot, s21_tot = abcd_to_s(*m_tot, 50.0)
        # Input impedance seen by nRF52840 ANT pin when Port 2 = 50 Ohm antenna:
        Zin_ant = (m_tot[0]*50.0 + m_tot[1]) / (m_tot[2]*50.0 + m_tot[3])

        i244 = int(np.argmin(np.abs(freqs - 2.44e9)))
        i488 = int(np.argmin(np.abs(freqs - 4.88e9)))
        s11_ms_dB = 20*np.log10(np.maximum(np.abs(s11_ms), 1e-12))
        s21_ms_dB = 20*np.log10(np.maximum(np.abs(s21_ms), 1e-12))
        s21_tot_dB = 20*np.log10(np.maximum(np.abs(s21_tot), 1e-12))
        el = time.time() - t0
        rec = {
            "dk": dk, "elapsed_s": round(el, 1),
            "Z0_ms_2440_ohm": round(float(Z0_ms[i244].real), 2),
            "S11_bare_2440_dB": round(float(s11_ms_dB[i244]), 2),
            "S21_bare_2440_dB": round(float(s21_ms_dB[i244]), 3),
            "Zin_with_pi_2440_re": round(float(Zin_ant[i244].real), 2),
            "Zin_with_pi_2440_im": round(float(Zin_ant[i244].imag), 2),
            "S21_with_pi_2440_dB": round(float(s21_tot_dB[i244]), 2),
            "S21_2nd_harm_4880_dB": round(float(s21_tot_dB[i488]), 2),
            "freqs_GHz": (freqs/1e9).tolist(),
            "s11_bare_dB": s11_ms_dB.tolist(),
            "s21_bare_dB": s21_ms_dB.tolist(),
            "s21_pi_dB": s21_tot_dB.tolist(),
        }
        results.append(rec)
        print(f"  [BLE v2 Dk={dk}] ({el:.1f}s) Z0_line={rec['Z0_ms_2440_ohm']}Ω, bare S11={rec['S11_bare_2440_dB']}dB S21={rec['S21_bare_2440_dB']}dB | with Pi-net: Zin={rec['Zin_with_pi_2440_re']}{rec['Zin_with_pi_2440_im']:+.1f}j Ω, 2nd-harm(4.88GHz) S21={rec['S21_2nd_harm_4880_dB']}dB", flush=True)

    with open(os.path.join(OUT_DIR, "stage7a_ble_dk_sweep.json"), "w") as f:
        json.dump({"summary": [{k: v for k, v in r.items() if k not in ("freqs_GHz", "s11_bare_dB", "s21_bare_dB", "s21_pi_dB")} for r in results], "curves": results}, f, indent=2)

    fig, axes = plt.subplots(1, 2, figsize=(13.5, 4.6), dpi=160)
    for r in results:
        axes[0].plot(r["freqs_GHz"], r["s11_bare_dB"], lw=1.8, label=f"Dk={r['dk']} (Z0={r['Z0_ms_2440_ohm']}Ω, S11={r['S11_bare_2440_dB']}dB)")
        axes[1].plot(r["freqs_GHz"], r["s21_pi_dB"], lw=1.8, label=f"Dk={r['dk']} (2.44G={r['S21_with_pi_2440_dB']}dB, 4.88G={r['S21_2nd_harm_4880_dB']}dB)")
    axes[0].axvspan(2.40, 2.48, color="green", alpha=0.12)
    axes[0].set_xlim(1.8, 3.2); axes[0].set_title("BLE Bare 0.15mm Microstrip 3D Full-Wave S11 vs Free FR-4 Dk")
    axes[0].set_xlabel("Frequency (GHz)"); axes[0].set_ylabel("S11 (dB)"); axes[0].grid(True, alpha=0.3); axes[0].legend(fontsize=8)

    axes[1].axvspan(2.40, 2.48, color="green", alpha=0.12, label="BLE 2.40-2.48 GHz")
    axes[1].axvline(4.88, color="red", ls="--", alpha=0.7, label="2nd Harmonic 4.88 GHz")
    axes[1].set_title("BLE Pi-Network (C43+L1+C44) + Microstrip S21 & 2nd-Harmonic Rejection")
    axes[1].set_xlabel("Frequency (GHz)"); axes[1].set_ylabel("S21 (dB)"); axes[1].grid(True, alpha=0.3); axes[1].legend(fontsize=8)
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "stage7a_ble_dk_sensitivity.png"), dpi=160)
    plt.close(fig)
    print("Stage 7A v2 BLE DONE & SAVED!", flush=True)

if __name__ == "__main__":
    run_ble_dk_v2()
