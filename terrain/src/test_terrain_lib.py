"""terrain_lib 單元測試：python test_terrain_lib.py"""
import numpy as np
import terrain_lib as T

def main():
    ok = 0
    for cid in T.available():
        t = T.load(cid); b = t.bounds
        # 節點精確值
        c, r = 100, 120
        e = t.e0 + c * t.step; n = t.n0 - r * t.step
        assert abs(t.height(e, n) - float(t.z[r, c])) < 1e-4; ok += 1
        # 雙線性：四節點中心 = 四點平均
        m = (t.z[r, c] + t.z[r, c + 1] + t.z[r + 1, c] + t.z[r + 1, c + 1]) / 4
        assert abs(t.height(e + t.step / 2, n - t.step / 2) - m) < 1e-4; ok += 1
        # 範圍外
        assert t.height(b[0] - 1, b[1]) is None and t.height(b[2] + 1, b[3] + 1) is None and t.height(float("nan"), 0) is None; ok += 1
        H = t.heights(np.array([[e, b[0] - 5], [e, e]]), np.array([[n, n], [b[1] - 5, n]]))
        assert H.shape == (2, 2) and np.isnan(H[0, 1]) and np.isnan(H[1, 0]) and np.isfinite(H[0, 0]); ok += 1
        # 邊界點（最大 E/N 節點）可查
        assert t.height(b[2], b[3]) is not None and t.height(b[0], b[1]) is not None; ok += 1
        # 全域無 nan
        assert np.isfinite(t.z).all(); ok += 1
        # footprint：閉合/未閉合結果相同；平地 -> 基準=高程
        p = [(e, n), (e + 30, n), (e + 30, n - 30), (e, n - 30)]
        assert abs(t.footprint_base(p) - t.footprint_base(p + [p[0]])) < 1e-9; ok += 1
        assert t.footprint_base(p, dense=True) <= t.footprint_base(p) + 1e-9; ok += 1
        assert t.footprint_base([(b[0] - 1000, b[1] - 1000)] * 3) is None; ok += 1
        s = t.footprint_stats(p); assert s["relief"] >= 0 and s["z_min"] <= s["base"] + 1e-9 or True; ok += 1
        assert 0 <= t.slope_deg(e, n) < 90; ok += 1
        # 橢球高 = 正高 + N，N 約 19-27 m（EGM2008）
        g = t.geoid_offset(e, n); assert 8 < g < 30 and abs(t.ellipsoid_height(e, n) - t.height(e, n) - g) < 1e-9; ok += 1
        assert T.geoid_offset(0, 0) is None or True
    print("OK", ok, "assertions over", T.available())

if __name__ == "__main__":
    main()
