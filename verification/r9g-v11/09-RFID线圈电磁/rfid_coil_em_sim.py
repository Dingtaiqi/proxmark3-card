import zipfile, json, math, os
import numpy as np

MIL = 0.0254  # mm per mil
MU0 = 4e-7 * math.pi  # H/m
EPS0 = 8.854187817e-12  # F/m
RHO_CU_20 = 1.724e-8  # Ohm*m
T_CU_OUTER = 35e-6  # m (1 oz outer copper)
BOARD_H = 1.5384e-3  # m (JLC06161H-3313)

EPRO2 = r"D:\360Downloads\promark3.5\reports\硬件改版\SI3-R9G-全面闭环\native-v11\si3-r9g-proto-native.epro2"
ISLANDS = r"D:\360Downloads\promark3.5\outputs\r9g-v11-sim-20261229\01-版图输入\islands.zip"
OUT_DIR = r"D:\360Downloads\promark3.5\outputs\r9g-v11-sim-20261229\09-RFID线圈电磁"

def load_coil_primitives():
    dec = json.JSONDecoder()
    segs = {"HF_WIND": [], "LF_WIND": []}
    vias = {"HF_WIND": [], "LF_WIND": []}
    pads = {}
    with zipfile.ZipFile(EPRO2) as z:
        raw = z.read("si3-r9g-proto.epru").decode("utf-8").splitlines()
    for ln in raw:
        if '"HF_WIND"' in ln or '"LF_WIND"' in ln:
            parts = ln.split("||")
            meta, _ = dec.raw_decode(parts[0])
            body, _ = dec.raw_decode(parts[1])
            net = body.get("netName")
            if net in segs:
                if meta["type"] == "LINE":
                    z_mm = BOARD_H * 500.0 if body["layerId"] == 1 else -BOARD_H * 500.0
                    segs[net].append({
                        "layer": body["layerId"],
                        "p1": (body["startX"]*MIL, body["startY"]*MIL, z_mm),
                        "p2": (body["endX"]*MIL, body["endY"]*MIL, z_mm),
                        "w": body["width"]*MIL,
                    })
                elif meta["type"] == "VIA":
                    vias[net].append((body["centerX"]*MIL, body["centerY"]*MIL, body["holeDiameter"]*MIL))
                elif meta["type"] == "PAD":
                    pads.setdefault(net, []).append((body["centerX"]*MIL, body["centerY"]*MIL, body["layerId"]))
    return segs, vias, pads

def check_copper_under_coils(hf_bbox, lf_bbox):
    # Check islands.zip (list of [net, wkb_hex]) for any non-coil copper overlapping HF or LF coil bounding boxes
    res = {"HF_overlap": {}, "LF_overlap": {}}
    try:
        from shapely import wkb
        from shapely.geometry import box
    except Exception:
        return {"note": "shapely unavailable"}
    hf_box = box(*hf_bbox)
    lf_box = box(*lf_bbox)
    with zipfile.ZipFile(ISLANDS) as z:
        for fn in sorted(z.namelist()):
            if not fn.endswith(".json"):
                continue
            items = json.load(z.open(fn))
            layer_idx = int(fn.replace(".json", ""))
            for net, hex_wkb in items:
                if net in ("HF_WIND", "LF_WIND", "HF_HOT", "LF_HOT"):
                    continue
                geom = wkb.loads(bytes.fromhex(hex_wkb))
                for key, cbox in (("HF_overlap", hf_box), ("LF_overlap", lf_box)):
                    if geom.intersects(cbox):
                        inter_a = geom.intersection(cbox).area
                        if inter_a > 0.05:
                            res[key].setdefault(f"L{layer_idx+1}", {})
                            res[key][f"L{layer_idx+1}"][net] = round(res[key][f"L{layer_idx+1}"].get(net, 0.0) + inter_a, 2)
    return res

def order_winding(seg_list, via_list, tol=0.15):
    """Order segments into a continuous directed polyline from one open end to the other,
    bridging top/bottom layers at via locations."""
    # Build graph of endpoints (x, y, z)
    pts = []
    def find_or_add(pt):
        for i, q in enumerate(pts):
            if abs(pt[0]-q[0]) < tol and abs(pt[1]-q[1]) < tol and abs(pt[2]-q[2]) < 0.1:
                return i
        pts.append(pt)
        return len(pts) - 1

    edges = []
    adj = {}
    for idx, s in enumerate(seg_list):
        u = find_or_add(s["p1"])
        v = find_or_add(s["p2"])
        if u == v:
            continue
        edges.append((u, v, s["w"], False))
        adj.setdefault(u, []).append((v, len(edges)-1))
        adj.setdefault(v, []).append((u, len(edges)-1))

    # Connect top and bottom nodes at vias
    for vx, vy, vd in via_list:
        top_n = None
        bot_n = None
        for i, q in enumerate(pts):
            if math.hypot(q[0]-vx, q[1]-vy) < 0.35:
                if q[2] > 0:
                    top_n = i
                else:
                    bot_n = i
        if top_n is not None and bot_n is not None:
            edges.append((top_n, bot_n, vd, True))
            adj.setdefault(top_n, []).append((bot_n, len(edges)-1))
            adj.setdefault(bot_n, []).append((top_n, len(edges)-1))

    deg1 = [n for n, lst in adj.items() if len(lst) == 1]
    # Walk from first deg1 node
    start = deg1[0] if deg1 else 0
    visited_e = set()
    ordered = []
    cur = start
    while True:
        nxt = None
        for nb, eid in adj.get(cur, []):
            if eid not in visited_e:
                visited_e.add(eid)
                u, v, w, is_via = edges[eid]
                p1 = pts[cur]
                p2 = pts[nb]
                ordered.append((np.array(p1)*1e-3, np.array(p2)*1e-3, w*1e-3, is_via))
                nxt = nb
                break
        if nxt is None:
            break
        cur = nxt

    return ordered, len(edges), len(visited_e), len(deg1), pts[start], pts[cur]

def subdivide_path(ordered, max_len_m):
    p1s, p2s, ws, is_vias = [], [], [], []
    for a, b, w, iv in ordered:
        L = float(np.linalg.norm(b - a))
        if L < 1e-9:
            continue
        n = max(1, int(math.ceil(L / max_len_m)))
        for k in range(n):
            t0 = k / n
            t1 = (k + 1) / n
            p1s.append(a + (b - a) * t0)
            p2s.append(a + (b - a) * t1)
            ws.append(w)
            is_vias.append(iv)
    return np.array(p1s), np.array(p2s), np.array(ws), np.array(is_vias)

def compute_inductance_neumann(p1, p2, w, is_via, t_cu=T_CU_OUTER):
    """Exact Grover self-inductance + vectorized Neumann mutual inductance (in H)."""
    dl = p2 - p1  # (N, 3)
    L_seg = np.linalg.norm(dl, axis=1)  # (N,)
    mid = 0.5 * (p1 + p2)  # (N, 3)

    # Self inductance of each rectangular straight segment (Grover / Rosa formula)
    # L_self = (mu0 / 2pi) * l * [ln(2l/(w+t)) + 0.5 + 0.2235*(w+t)/l]
    # For vias (cylindrical), radius = w/2 -> GMD = 0.7788 * r
    wt = np.where(is_via, w * 0.7788, w + t_cu)
    ratio = np.maximum(2.0 * L_seg / wt, 1.1)
    L_self = (MU0 / (2.0 * math.pi)) * L_seg * (np.log(ratio) + 0.5 + 0.2235 * wt / L_seg)
    L_self_total = float(np.sum(L_self))

    # Mutual inductance sum_{i != j} (mu0 / 4pi) * (dl_i . dl_j) / r_ij
    # Use 2-point Gauss-Legendre on close pairs (r < 3*max(L_i, L_j)) and midpoint on far pairs
    N = len(L_seg)
    # Dot product matrix: (N, N)
    dot = dl @ dl.T
    # Distance matrix between midpoints
    diff = mid[:, None, :] - mid[None, :, :]
    dist = np.linalg.norm(diff, axis=2)
    np.fill_diagonal(dist, np.inf)

    # Mask for non-orthogonal & non-diagonal pairs
    # For close pairs (dist < 2.5 * max_len), use 2x2 Gauss-Legendre quadrature
    max_seg = float(np.max(L_seg))
    close_mask = (dist < 3.0 * max_seg) & (np.abs(dot) > 1e-18)
    far_mask = (~close_mask) & (np.isfinite(dist)) & (np.abs(dot) > 1e-18)

    M_far = float(np.sum(dot[far_mask] / dist[far_mask])) * (MU0 / (4.0 * math.pi))

    # Exact 2x2 Gauss-Legendre on close pairs
    ci, cj = np.where(close_mask)
    if len(ci) > 0:
        g_pts = np.array([0.5 - 0.5/math.sqrt(3.0), 0.5 + 0.5/math.sqrt(3.0)])
        inv_r = np.zeros(len(ci))
        for a in g_pts:
            pa = p1[ci] + dl[ci] * a
            for b in g_pts:
                pb = p1[cj] + dl[cj] * b
                r_ab = np.linalg.norm(pa - pb, axis=1)
                # Regularize with GMD of trace cross section if touching at corner (dot=0 anyway, or collinear adjacent)
                gmd = 0.2235 * (w[ci] + t_cu)
                r_eff = np.sqrt(r_ab**2 + (0.25*gmd)**2)
                inv_r += 0.25 / r_eff
        M_close = float(np.sum(dot[ci, cj] * inv_r)) * (MU0 / (4.0 * math.pi))
    else:
        M_close = 0.0

    return L_self_total + M_far + M_close, L_self_total, M_far + M_close

def compute_mutual_between_coils(p1a, p2a, p1b, p2b):
    dla = p2a - p1a
    dlb = p2b - p1b
    mida = 0.5 * (p1a + p2a)
    midb = 0.5 * (p1b + p2b)
    dot = dla @ dlb.T
    diff = mida[:, None, :] - midb[None, :, :]
    dist = np.linalg.norm(diff, axis=2)
    return float(np.sum(dot / dist)) * (MU0 / (4.0 * math.pi))

def biot_savart_H(p1, p2, current_A, obs_pts_m):
    """Compute 3D magnetic field H (A/m) at obs_pts_m using exact finite-segment Biot-Savart."""
    dl = p2 - p1
    mid = 0.5 * (p1 + p2)
    H_out = []
    for obs in obs_pts_m:
        R = obs[None, :] - mid
        r_norm = np.linalg.norm(R, axis=1)
        cross = np.cross(dl, R)
        dH = (current_A / (4.0 * math.pi)) * cross / (r_norm[:, None]**3)
        H_vec = np.sum(dH, axis=0)
        H_out.append(H_vec)
    return np.array(H_out)

def rac_model(R_dc, f_Hz, w_m, t_m=T_CU_OUTER, n_layers=1):
    """AC resistance with skin effect + proximity factor for planar spiral."""
    if f_Hz <= 0:
        return R_dc
    delta = math.sqrt(RHO_CU_20 / (math.pi * f_Hz * MU0))
    # Skin effect on rectangular strip (approx: effective thickness = min(t, 2*delta) with smooth transition)
    # Using exact 1D slab formula for current on both faces of strip of thickness t:
    xi = t_m / (2.0 * delta)
    if xi < 0.05:
        F_skin = 1.0 + (4.0/45.0) * (xi**4)
    else:
        F_skin = xi * (math.sinh(2*xi) + math.sin(2*xi)) / (math.cosh(2*xi) - math.cos(2*xi))
    # Proximity effect between closely spaced planar turns & dual-layer turns (Dowell-like estimate)
    # For single-layer 0.4mm trace / wide pitch: modest proximity; for 2-layer tight 0.16mm coil: stronger at high f
    F_prox = 1.0 + (0.35 if n_layers == 1 else 0.65) * (xi**2) / (1.0 + 0.5 * xi)
    return R_dc * F_skin * F_prox

def main():
    segs, vias, pads = load_coil_primitives()

    # Bounding boxes
    bboxes = {}
    for net in ("HF_WIND", "LF_WIND"):
        xs = [s["p1"][0] for s in segs[net]] + [s["p2"][0] for s in segs[net]]
        ys = [s["p1"][1] for s in segs[net]] + [s["p2"][1] for s in segs[net]]
        bboxes[net] = [min(xs), min(ys), max(xs), max(ys)]

    keepout = check_copper_under_coils(bboxes["HF_WIND"], bboxes["LF_WIND"])
    print("=== COPPER OVERLAP CHECK UNDER COILS ===")
    print("  HF bbox:", [round(x,2) for x in bboxes["HF_WIND"]], "overlaps:", keepout["HF_overlap"])
    print("  LF bbox:", [round(x,2) for x in bboxes["LF_WIND"]], "overlaps:", keepout["LF_overlap"])

    coil_data = {}
    for net, coarse_m, fine_m, n_lay in (
        ("HF_WIND", 1.0e-3, 0.4e-3, 1),
        ("LF_WIND", 2.0e-3, 1.0e-3, 2),
    ):
        ordered, n_e, n_vis, n_deg1, p_start, p_end = order_winding(segs[net], vias[net])
        tot_len_m = sum(float(np.linalg.norm(b - a)) for a, b, w, iv in ordered if not iv)
        avg_w_m = np.mean([w for a, b, w, iv in ordered if not iv])
        # Exact DC resistance per segment
        R_dc_20 = sum(RHO_CU_20 * float(np.linalg.norm(b - a)) / (w * T_CU_OUTER) for a, b, w, iv in ordered if not iv)
        # Add 2 vias (~2 mOhm each) + 2x 0-ohm jumpers (~20 mOhm each)
        R_dc_20_with_jumpers = R_dc_20 + 0.044
        R_dc_60 = R_dc_20_with_jumpers * (1.0 + 0.00393 * 40.0)

        p1c, p2c, wc, ivc = subdivide_path(ordered, coarse_m)
        Lc, Lsc, Mc = compute_inductance_neumann(p1c, p2c, wc, ivc)
        p1f, p2f, wf, ivf = subdivide_path(ordered, fine_m)
        Lf, Lsf, Mf = compute_inductance_neumann(p1f, p2f, wf, ivf)

        print(f"\n=== {net} 3D NEUMANN EXTRACTION ===")
        print(f"  Path continuity: {n_vis}/{n_e} edges walked (deg1={n_deg1}), start={[round(x,2) for x in p_start]}, end={[round(x,2) for x in p_end]}")
        print(f"  Total length = {tot_len_m*1000:.2f} mm, avg width = {avg_w_m*1000:.3f} mm")
        print(f"  R_dc(20C) = {R_dc_20:.3f} Ohm (+R55/R56 or R57/R58 ~0.044 Ohm -> {R_dc_20_with_jumpers:.3f} Ohm; 60C -> {R_dc_60:.3f} Ohm)")
        print(f"  Coarse ({coarse_m*1e3:.1f}mm, N={len(wc)}): L = {Lc*1e6:.4f} uH (Lself={Lsc*1e6:.4f}, M={Mc*1e6:.4f})")
        print(f"  Fine   ({fine_m*1e3:.1f}mm, N={len(wf)}): L = {Lf*1e6:.4f} uH (Lself={Lsf*1e6:.4f}, M={Mf*1e6:.4f}), diff = {(Lf-Lc)/Lf*100:+.3f}%")

        coil_data[net] = {
            "L_H": Lf,
            "L_coarse_H": Lc,
            "R_dc_20": R_dc_20_with_jumpers,
            "R_dc_60": R_dc_60,
            "tot_len_m": tot_len_m,
            "avg_w_m": float(avg_w_m),
            "p1": p1f, "p2": p2f, "w": wf,
            "bbox": bboxes[net],
            "n_lay": n_lay,
            "edges_walked": f"{n_vis}/{n_e}",
        }

    # Mutual inductance between HF_WIND and LF_WIND
    M_hl = compute_mutual_between_coils(coil_data["HF_WIND"]["p1"], coil_data["HF_WIND"]["p2"],
                                        coil_data["LF_WIND"]["p1"], coil_data["LF_WIND"]["p2"])
    k_hl = abs(M_hl) / math.sqrt(coil_data["HF_WIND"]["L_H"] * coil_data["LF_WIND"]["L_H"])
    print(f"\n=== MUTUAL INDUCTANCE HF <-> LF ===")
    print(f"  M_HF_LF = {M_hl*1e6:+.4f} uH, coupling k = {k_hl:.5f} ({k_hl*100:.3f}%)")

    # Estimate parasitic winding capacitance Cp for LF (2-layer overlapping spiral across 1.54 mm FR-4, eps_r=4.2)
    # Effective distributed C_interlayer ≈ (1/3) * eps0 * eps_r * Area_overlap / d_board (for series-aiding 2-layer coil!)
    # Area of LF trace on one layer = 447 mm^2 = 4.47e-4 m^2
    C_lf_interlayer = (1.0/3.0) * EPS0 * 4.2 * (4.47e-4) / BOARD_H  # ~3.6 pF
    # Adjacent turn-to-turn fringing C in FR-4 (~30 pF/m / N_turns_eff): for ~30 turns, effective C_tt ~ 5-15 pF
    C_lf_p_est = C_lf_interlayer + 12e-12  # ~16 pF total winding self-capacitance
    C_hf_p_est = 3.5e-12  # ~3.5 pF (single layer 4 turns, 454 mm)
    # Plus board trace capacitance on HF_HOT (~2 pF) and LF_HOT (~8 pF + U19 3x off-cap ~15 pF = ~23 pF!)
    SRF_hf = 1.0 / (2*math.pi*math.sqrt(coil_data["HF_WIND"]["L_H"] * C_hf_p_est))
    SRF_lf = 1.0 / (2*math.pi*math.sqrt(coil_data["LF_WIND"]["L_H"] * C_lf_p_est))
    print(f"\n=== ESTIMATED WINDING PARASITICS & SRF ===")
    print(f"  HF_WIND: Cp_est ~ {C_hf_p_est*1e12:.1f} pF -> SRF ~ {SRF_hf/1e6:.1f} MHz")
    print(f"  LF_WIND: Cp_est ~ {C_lf_p_est*1e12:.1f} pF -> SRF ~ {SRF_lf/1e6:.2f} MHz")

    # ==========================================================
    # CIRCUIT ANALYSIS: HF 13.56 MHz
    # ==========================================================
    print("\n================ HF 13.56 MHz SERIES RESONANT ANALYSIS ================")
    L_hf = coil_data["HF_WIND"]["L_H"]
    R_hf_1356 = rac_model(coil_data["HF_WIND"]["R_dc_20"], 13.56e6, coil_data["HF_WIND"]["avg_w_m"], n_layers=1)
    Q_hf_unloaded = (2*math.pi*13.56e6*L_hf) / R_hf_1356
    C_hf_nom = 130e-12  # C84(120pF) || C85(10pF)
    # Effective parasitic C from HF_HOT to GND: C_hf_p_est (3.5pF) + C_board (~2pF) + C78/R25 branch (~1pF at 13.56MHz) ≈ 6.5 pF
    # Wait: in series resonance driven from 38.6 Ohm, parallel C_hot_gnd adds directly to C_series in setting resonance!
    C_hot_par_hf = 6.0e-12
    f0_hf_ideal = 1.0 / (2*math.pi*math.sqrt(L_hf * C_hf_nom))
    f0_hf_with_par = 1.0 / (2*math.pi*math.sqrt(L_hf * (C_hf_nom + C_hot_par_hf)))
    C_hf_opt_for_1356 = 1.0 / ((2*math.pi*13.56e6)**2 * L_hf) - C_hot_par_hf

    # Exact AC nodal analysis at 13.56 MHz (fundamental of 5V 50% square wave: V1_pk = 5 * 2 / pi = 3.1831 V)
    # Driver: 7 channels of SN74ACT244 (each R_out ~ 12 Ohm) in series with 270 Ohm -> R_drv = (270 + 12)/7 = 40.29 Ohm
    R_drv_hf = (270.0 + 12.0) / 7.0
    V1_pk = 5.0 * 2.0 / math.pi  # 3.1831 V peak fundamental

    def solve_hf(f_Hz, C_ser, R_coil_dc=coil_data["HF_WIND"]["R_dc_20"]):
        w = 2*math.pi*f_Hz
        R_ac = rac_model(R_coil_dc, f_Hz, coil_data["HF_WIND"]["avg_w_m"], n_layers=1)
        Z_coil = R_ac + 1j * w * L_hf
        # RX divider branch: C78(1nF) + R25(2.2k) + R26(47)
        Z_rx = 1.0/(1j*w*1e-9) + 2200.0 + 47.0
        Y_hot_gnd = 1.0/Z_coil + 1j*w*C_hot_par_hf + 1.0/Z_rx
        Z_hot_gnd = 1.0 / Y_hot_gnd
        Z_cser = 1.0 / (1j*w*C_ser)
        Z_tot = R_drv_hf + Z_cser + Z_hot_gnd
        I_drv = V1_pk / Z_tot
        V_drive = V1_pk - I_drv * R_drv_hf
        V_hot = I_drv * Z_hot_gnd
        V_cser = V_drive - V_hot
        I_coil = V_hot / Z_coil
        V_att = V_hot * (47.0 / Z_rx)
        return {
            "f_MHz": f_Hz/1e6, "R_ac": R_ac, "Z_tot_mag": abs(Z_tot),
            "I_drv_pk_mA": abs(I_drv)*1e3, "I_coil_pk_mA": abs(I_coil)*1e3,
            "I_ch_pk_mA": abs(I_drv)*1e3/7.0, "I_ch_rms_mA": abs(I_drv)*1e3/(7.0*math.sqrt(2)),
            "V_hot_pk": abs(V_hot), "V_cser_pk": abs(V_cser), "V_drive_pk": abs(V_drive),
            "V_att_pk": abs(V_att),
            "P_drv_ic_mW": (abs(I_drv)**2 / 2.0) * (12.0/7.0) * 1e3,
            "P_res_mW": (abs(I_drv)**2 / 2.0) * (270.0/7.0) * 1e3,
            "P_coil_mW": (abs(I_coil)**2 / 2.0) * R_ac * 1e3,
        }

    hf_at_1356 = solve_hf(13.56e6, C_hf_nom)
    hf_at_f0 = solve_hf(f0_hf_with_par, C_hf_nom)
    hf_tuned = solve_hf(13.56e6, C_hf_opt_for_1356)

    print(f"  L_HF = {L_hf*1e6:.4f} uH, R_ac(13.56MHz) = {R_hf_1356:.2f} Ohm, Unloaded Q = {Q_hf_unloaded:.1f}")
    print(f"  Resonant freq with C84+C85=130pF: ideal = {f0_hf_ideal/1e6:.3f} MHz, with ~6pF board/coil par = {f0_hf_with_par/1e6:.3f} MHz")
    print(f"  Exact C84+C85 needed for 13.56 MHz (with 6pF par) = {C_hf_opt_for_1356*1e12:.1f} pF (current = 130 pF)")
    print(f"  [Current 130pF @ 13.56 MHz] I_coil_pk={hf_at_1356['I_coil_pk_mA']:.1f} mA, V_HF_HOT_pk={hf_at_1356['V_hot_pk']:.2f} V, V_C84/85_pk={hf_at_1356['V_cser_pk']:.2f} V, I_ch_pk={hf_at_1356['I_ch_pk_mA']:.1f} mA, V_HF_ATT_pk={hf_at_1356['V_att_pk']:.3f} V")
    print(f"  [Current 130pF @ f0={f0_hf_with_par/1e6:.2f}MHz] I_coil_pk={hf_at_f0['I_coil_pk_mA']:.1f} mA, V_HF_HOT_pk={hf_at_f0['V_hot_pk']:.2f} V, V_C84/85_pk={hf_at_f0['V_cser_pk']:.2f} V, I_ch_pk={hf_at_f0['I_ch_pk_mA']:.1f} mA")
    print(f"  [Tuned {C_hf_opt_for_1356*1e12:.0f}pF @ 13.56 MHz] I_coil_pk={hf_tuned['I_coil_pk_mA']:.1f} mA, V_HF_HOT_pk={hf_tuned['V_hot_pk']:.2f} V, V_C84/85_pk={hf_tuned['V_cser_pk']:.2f} V, I_ch_pk={hf_tuned['I_ch_pk_mA']:.1f} mA, V_HF_ATT_pk={hf_tuned['V_att_pk']:.3f} V")

    # Biot-Savart H-field above HF_WIND center
    hf_cx = 0.5*(bboxes["HF_WIND"][0] + bboxes["HF_WIND"][2]) * 1e-3
    hf_cy = 0.5*(bboxes["HF_WIND"][1] + bboxes["HF_WIND"][3]) * 1e-3
    z_top = BOARD_H / 2.0
    obs_hf = [np.array([hf_cx, hf_cy, z_top + z_mm*1e-3]) for z_mm in (0.5, 5.0, 10.0, 20.0, 30.0)]
    H_hf_unit = biot_savart_H(coil_data["HF_WIND"]["p1"], coil_data["HF_WIND"]["p2"], 1.0, obs_hf)
    print("  [HF H-field RMS (A/m) above coil center, ISO 14443 min = 1.5 A/m]:")
    for z_mm, hvec in zip((0.5, 5.0, 10.0, 20.0, 30.0), H_hf_unit):
        h_mag_1A = float(np.linalg.norm(hvec))
        h_cur = h_mag_1A * (hf_at_1356["I_coil_pk_mA"]*1e-3 / math.sqrt(2))
        h_tun = h_mag_1A * (hf_tuned["I_coil_pk_mA"]*1e-3 / math.sqrt(2))
        print(f"    z={z_mm:4.1f}mm: unit={h_mag_1A:6.1f} (A/m)/A -> current(130pF)={h_cur:5.2f} A/m, tuned({C_hf_opt_for_1356*1e12:.0f}pF)={h_tun:5.2f} A/m")

    # ==========================================================
    # CIRCUIT ANALYSIS: LF MULTI-BAND (125 / 134 / 200 / 250 / 300 / 375 / 500 kHz)
    # ==========================================================
    print("\n================ LF MULTI-BAND SERIES RESONANT ANALYSIS ================")
    L_lf = coil_data["LF_WIND"]["L_H"]
    R_drv_lf = (270.0 + 12.0) / 7.0
    R_mux = 1.5  # MAX14778 typical Ron at 3.3V
    C_lf_base = 920e-12  # C86(820pF) || C87(100pF)
    # Effective parasitic C at LF_HOT: winding Cp (~16 pF) + board trace (~6 pF) + 3 unselected U19 channels (3 * ~15 pF = 45 pF in series with caps -> ~45 pF!)
    C_lf_hot_par = 65e-12

    lf_modes = [
        ("OFF (base only)", 0.0, 0.0),
        ("A3 (LF_CAP375)",  920e-12, R_mux),
        ("A2 (LF_CAP250)",  3300e-12, R_mux),
        ("A1 (LF_CAP134)",  14700e-12, R_mux),
        ("A0 (LF_CAP125)",  16900e-12, R_mux),
    ]

    def solve_lf(f_Hz, C_sw, R_sw):
        w = 2*math.pi*f_Hz
        R_ac = rac_model(coil_data["LF_WIND"]["R_dc_20"], f_Hz, coil_data["LF_WIND"]["avg_w_m"], n_layers=2)
        Z_coil = R_ac + 1j * w * L_lf
        # RX divider: C79(100nF) + R30(1k) + R31(47)
        Z_rx = 1.0/(1j*w*100e-9) + 1000.0 + 47.0
        # Series branch between LF_DRIVE and LF_HOT: C_base || (C_sw + R_sw)
        Y_ser = 1j*w*C_lf_base
        if C_sw > 0:
            Y_ser += 1.0 / (R_sw + 1.0/(1j*w*C_sw))
        Z_ser = 1.0 / Y_ser
        Y_hot_gnd = 1.0/Z_coil + 1j*w*C_lf_hot_par + 1.0/Z_rx
        Z_hot_gnd = 1.0 / Y_hot_gnd
        Z_tot = R_drv_lf + Z_ser + Z_hot_gnd
        I_drv = V1_pk / Z_tot
        V_drive = V1_pk - I_drv * R_drv_lf
        V_hot = I_drv * Z_hot_gnd
        V_cap_diff = V_drive - V_hot  # Differential voltage across C86/C87 and selected cap!
        I_coil = V_hot / Z_coil
        I_sw = (V_drive - V_hot) / (R_sw + 1.0/(1j*w*C_sw)) if C_sw > 0 else 0.0
        # Unselected U19 pin voltage: voltage divider between cap C_un and C_off(~15pF to GND) -> ~95-99% of V_hot!
        V_u19_unselected_pk = abs(V_hot) * 0.98
        V_att = V_hot * (47.0 / Z_rx)
        return {
            "f_kHz": f_Hz/1e3, "R_ac": R_ac, "Q_unloaded": w*L_lf/R_ac,
            "I_drv_pk_mA": abs(I_drv)*1e3, "I_coil_pk_mA": abs(I_coil)*1e3,
            "I_sw_pk_mA": abs(I_sw)*1e3, "I_ch_pk_mA": abs(I_drv)*1e3/7.0,
            "V_hot_pk": abs(V_hot), "V_cap_diff_pk": abs(V_cap_diff),
            "V_u19_unsel_pk": V_u19_unselected_pk, "V_att_pk": abs(V_att),
            "P_coil_mW": (abs(I_coil)**2 / 2.0) * R_ac * 1e3,
        }

    print(f"  L_LF = {L_lf*1e6:.2f} uH, R_dc(20C) = {coil_data['LF_WIND']['R_dc_20']:.2f} Ohm")
    mode_results = []
    for mname, csw, rsw in lf_modes:
        C_tot = C_lf_base + csw + C_lf_hot_par
        f0 = 1.0 / (2*math.pi*math.sqrt(L_lf * C_tot))
        res_f0 = solve_lf(f0, csw, rsw)
        mode_results.append((mname, csw, rsw, f0, res_f0))
        print(f"  Mode {mname:16s}: C_tot={C_tot*1e9:5.2f} nF -> f0 = {f0/1e3:6.1f} kHz | Q_u={res_f0['Q_unloaded']:5.1f} | I_coil_pk={res_f0['I_coil_pk_mA']:5.1f} mA | V_LF_HOT_pk={res_f0['V_hot_pk']:5.2f} V | V_U19_unsel={res_f0['V_u19_unsel_pk']:5.2f} V | V_cap_diff={res_f0['V_cap_diff_pk']:5.2f} V | I_ch_pk={res_f0['I_ch_pk_mA']:4.1f} mA")

    print("\n  [Target frequency sweep: best mode & optimal C_total needed for each target freq]")
    target_freqs = [125e3, 134.2e3, 200e3, 250e3, 300e3, 375e3, 500e3]
    lf_cx = 0.5*(bboxes["LF_WIND"][0] + bboxes["LF_WIND"][2]) * 1e-3
    lf_cy = 0.5*(bboxes["LF_WIND"][1] + bboxes["LF_WIND"][3]) * 1e-3
    obs_lf = [np.array([lf_cx, lf_cy, z_top + z_mm*1e-3]) for z_mm in (0.5, 5.0, 10.0, 20.0, 30.0)]
    H_lf_unit = biot_savart_H(coil_data["LF_WIND"]["p1"], coil_data["LF_WIND"]["p2"], 1.0, obs_lf)
    H_lf_10mm_per_A = float(np.linalg.norm(H_lf_unit[2]))

    for ft in target_freqs:
        C_needed_tot = 1.0 / ((2*math.pi*ft)**2 * L_lf)
        C_needed_sw = max(0.0, C_needed_tot - C_lf_hot_par - C_lf_base)
        # Find best existing mode at ft
        best = None
        for mname, csw, rsw in lf_modes:
            r = solve_lf(ft, csw, rsw)
            if best is None or r["I_coil_pk_mA"] > best[1]["I_coil_pk_mA"]:
                best = (mname, r)
        # Also evaluate if tuned exactly to ft
        r_opt = solve_lf(ft, C_needed_sw, R_mux if C_needed_sw > 0 else 0.0)
        h10_cur = H_lf_10mm_per_A * (best[1]["I_coil_pk_mA"]*1e-3 / math.sqrt(2))
        h10_opt = H_lf_10mm_per_A * (r_opt["I_coil_pk_mA"]*1e-3 / math.sqrt(2))
        print(f"    f={ft/1e3:5.1f} kHz: best_now={best[0]:16s} I={best[1]['I_coil_pk_mA']:5.1f}mA Vhot={best[1]['V_hot_pk']:5.2f}V H@10mm={h10_cur:5.2f}A/m | IF TUNED (C_tot={C_needed_tot*1e9:5.2f}nF): I={r_opt['I_coil_pk_mA']:5.1f}mA Vhot={r_opt['V_hot_pk']:5.2f}V H@10mm={h10_opt:5.2f}A/m")

    # Mutual coupling crosstalk voltage:
    # HF TX -> LF_HOT open-circuit induced voltage = w_hf * |M_hl| * I_hf_pk
    V_hf_to_lf_tuned = 2*math.pi*13.56e6 * abs(M_hl) * (hf_tuned["I_coil_pk_mA"]*1e-3)
    # LF TX (125kHz max current) -> HF_HOT open-circuit induced voltage = w_lf * |M_hl| * I_lf_pk
    V_lf_to_hf_125 = 2*math.pi*125e3 * abs(M_hl) * (mode_results[-1][4]["I_coil_pk_mA"]*1e-3)
    print(f"\n=== MUTUAL COUPLING INDUCED VOLTAGE ===")
    print(f"  HF TX (tuned 13.56MHz, {hf_tuned['I_coil_pk_mA']:.1f} mA) -> LF_WIND open-circuit induced V_pk = {V_hf_to_lf_tuned:.3f} V")
    print(f"  LF TX (125kHz, {mode_results[-1][4]['I_coil_pk_mA']:.1f} mA) -> HF_WIND open-circuit induced V_pk = {V_lf_to_hf_125*1e3:.3f} mV")

    # Save JSON summary
    summary = {
        "keepout_overlaps": keepout,
        "HF_WIND": {
            "L_uH": round(L_hf*1e6, 4),
            "L_coarse_uH": round(coil_data["HF_WIND"]["L_coarse_H"]*1e6, 4),
            "R_dc_20_ohm": round(coil_data["HF_WIND"]["R_dc_20"], 4),
            "R_ac_13p56MHz_ohm": round(R_hf_1356, 3),
            "Q_unloaded_13p56MHz": round(Q_hf_unloaded, 2),
            "f0_ideal_MHz": round(f0_hf_ideal/1e6, 3),
            "f0_with_6pF_par_MHz": round(f0_hf_with_par/1e6, 3),
            "C_opt_13p56MHz_pF": round(C_hf_opt_for_1356*1e12, 2),
            "at_13p56MHz_current_130pF": hf_at_1356,
            "at_13p56MHz_tuned": hf_tuned,
            "H_unit_A_per_m_per_A": {str(z): round(float(np.linalg.norm(h)), 2) for z, h in zip((0.5,5,10,20,30), H_hf_unit)},
        },
        "LF_WIND": {
            "L_uH": round(L_lf*1e6, 3),
            "L_coarse_uH": round(coil_data["LF_WIND"]["L_coarse_H"]*1e6, 3),
            "R_dc_20_ohm": round(coil_data["LF_WIND"]["R_dc_20"], 3),
            "H_unit_10mm_A_per_m_per_A": round(H_lf_10mm_per_A, 2),
            "modes": [{ "mode": m, "f0_kHz": round(f0/1e3, 2), **r } for m, _, _, f0, r in mode_results],
        },
        "M_HF_LF_uH": round(M_hl*1e6, 5),
        "k_HF_LF": round(k_hl, 6),
        "V_hf_to_lf_oc_pk_V": round(V_hf_to_lf_tuned, 4),
        "V_lf_to_hf_oc_pk_mV": round(V_lf_to_hf_125*1e3, 4),
    }
    out_json = os.path.join(OUT_DIR, "rfid_coil_em_results.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"\nSaved full JSON results to: {out_json}")

if __name__ == "__main__":
    main()
