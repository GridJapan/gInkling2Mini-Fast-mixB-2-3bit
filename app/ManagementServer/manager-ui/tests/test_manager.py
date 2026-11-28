"""管理サーバー（manager.py）のテスト。Windows で実行する（ctypes の kernel32 を使うため）。

python -m unittest discover -s app\\ManagementServer\\manager-ui\\tests -v
manager.py は読み込むと作業場の run\\ に鍵を作るので、一時フォルダに作業場の形で写してから読み込む（リポジトリを汚さない）。
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent.parent                    # <リポジトリ>\app\ManagementServer
MIXB = "inkling2_mixb"


def load_manager(tmp: Path):
    internal = tmp / "ws" / "_internal"
    (internal / "manager-ui").mkdir(parents=True)
    shutil.copy(SERVER / "manager-ui" / "manager.py", internal / "manager-ui" / "manager.py")
    shutil.copytree(SERVER / "model-profiles", internal / "model-profiles")
    spec = importlib.util.spec_from_file_location("manager_under_test", internal / "manager-ui" / "manager.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, internal


@unittest.skipUnless(sys.platform == "win32", "Windows 専用")
class ManagerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.m, cls.internal = load_manager(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def settings_file(self) -> Path:
        return self.internal / "model-settings" / f"{MIXB}.json"

    def tearDown(self):
        self.settings_file().unlink(missing_ok=True)

    def test_only_mixb_is_registered(self):
        profiles = self.m.model_profiles(max_age=0)
        self.assertEqual(self.m.profile_errors, [])
        self.assertEqual([p["id"] for p in profiles], [MIXB])

    def test_mixb_profile(self):
        s = self.m.settings(MIXB)
        self.assertEqual(s["modelName"], "Inkling 2 Mini Fast mixB（画像対応）")
        self.assertEqual((s["proxyPort"], s["serverPort"], s["allowLan"]), (8232, 8233, False))
        # 既定は 256K: KV q4_0・-ub 512・mmproj は CPU・計算用の領域は段の computeMiB
        self.assertEqual((s["contextSize"], s["ubatch"], s["kvCacheType"], s["mmprojOnGpu"]), (262144, 512, "q4_0", False))
        self.assertEqual((s["tierComputeMiB"], s["argsWhenOffloading"], s["gpuExpertLayers"]), (1530, [], "auto"))
        self.assertEqual(s["enginePathPrepend"], [])

    def test_bad_profiles_are_rejected(self):
        good = json.loads((SERVER / "model-profiles" / f"{MIXB}.json").read_text(encoding="utf-8"))
        for change in ({"id": "Bad Id"}, {"serverPort": 8232}, {"args": ["--port", "1"]},
                       {"engine": {**good["engine"], "dirName": "..\\x"}},
                       {"network": {"allowLanDefault": True, "authRequiredWhenLan": False}}):
            profile, why = self.m.validate_profile({**good, **change}, "t.json")
            self.assertIsNone(profile, change)
            self.assertTrue(why)

    def test_model_settings_override(self):
        self.m.write_model_settings(MIXB, {"proxyPort": 8242, "serverPort": 8243, "contextSize": 16384, "gpuExpertLayers": 5})
        s = self.m.settings(MIXB)
        self.assertEqual((s["proxyPort"], s["serverPort"], s["contextSize"], s["gpuExpertLayers"]), (8242, 8243, 16384, 5))
        self.assertEqual(s["kvCacheType"], "q8_0")             # 64K 以下の段

    def test_model_and_engine_locations(self):
        # 既定は作業場の models\<dirName> と engines\inkling-fast。modelDir・engineDir で別の場所も選べる
        s = self.m.settings(MIXB)
        ws = self.internal.parent
        self.assertEqual(self.m.model_dir_candidates(s)[-1], ws / "models" / "Inkling-2-Mini-Unbound-mixB")
        self.assertEqual(self.m.engine_dir_candidates(s), [ws / "engines" / "inkling-fast"])
        d = self.tmp / "own-build" / "bin"
        d.mkdir(parents=True)
        (d / "llama-server.exe").write_bytes(b"")
        self.m.write_model_settings(MIXB, {"engineDir": str(d), "enginePathPrepend": [r"D:\cuda\bin"], "modelDir": r"D:\models\mixB"})
        s = self.m.settings(MIXB)
        self.assertEqual(self.m.find_engine(s), d / "llama-server.exe")
        self.assertEqual(self.m.model_dir_candidates(s)[0], Path(r"D:\models\mixB"))
        parts = self.m.engine_env(s, d / "llama-server.exe")["PATH"].split(os.pathsep)
        self.assertEqual(parts[:2], [r"D:\cuda\bin", str(d)])

    def test_gpu_plan_256k(self):
        # RTX 4070 SUPER（空き 11.5GB 前後）での実測と同じ置き方: 0〜5・22・23 層を CPU
        s = self.m.settings(MIXB)
        n, cpu, need = self.m.plan_gpu_layers(s, 11500)
        self.assertEqual(cpu, [0, 1, 2, 3, 4, 5, 22, 23])
        self.assertLessEqual(need, 11500)
        self.assertIsInstance(self.m.plan_gpu_layers(s, 3000), str)     # 入らなければ理由の文字列

    def test_gpu_plan_64k(self):
        self.m.write_model_settings(MIXB, {"contextSize": 65536})
        s = self.m.settings(MIXB)
        self.assertEqual(self.m.plan_gpu_layers(s, 11500)[1], [22, 23])
        self.assertEqual(self.m.plan_gpu_layers(s, 16000)[1], [])
        cmd = self.m.server_command(s, Path("C:/e/llama-server.exe"), Path("C:/m/a.gguf"), Path("C:/m/p.gguf"), [22, 23])
        self.assertEqual(cmd[cmd.index("-ot") + 1], r"blk\.(22|23)\.ffn_.*_exps=CPU")
        self.assertEqual((cmd[cmd.index("-ctk") + 1], cmd[cmd.index("-c") + 1]), ("q8_0", "65536"))

    def test_server_command(self):
        s = self.m.settings(MIXB)
        cmd = self.m.server_command(s, Path("C:/e/llama-server.exe"), Path("C:/m/a.gguf"), Path("C:/m/p.gguf"), [0, 1, 23])
        self.assertIn("--mmproj", cmd)
        self.assertIn("--no-mmproj-offload", cmd)
        self.assertEqual(cmd[cmd.index("-c") + 1], "262144")
        self.assertEqual((cmd[cmd.index("-ctk") + 1], cmd[cmd.index("-ctv") + 1], cmd[cmd.index("-ub") + 1]), ("q4_0", "q4_0", "512"))
        self.assertEqual(cmd[cmd.index("--host") + 1], "127.0.0.1")
        self.assertEqual(cmd[cmd.index("--alias") + 1], MIXB)
        self.assertEqual(cmd[cmd.index("-lm") + 1], "none")
        self.assertEqual(cmd[cmd.index("-ot") + 1], r"blk\.(0|1|23)\.ffn_.*_exps=CPU")

    def test_idle_exit_setting(self):
        # 既定 600 秒。環境変数が先、無ければ _internal\manager-settings.json の idleExitSeconds
        old = os.environ.pop("LLM_MANAGER_IDLE_EXIT_SECONDS", None)
        try:
            self.assertEqual(self.m._manager_idle_exit_seconds(), 600)
            (self.internal / "manager-settings.json").write_text('{"idleExitSeconds": 90}', encoding="utf-8")
            self.assertEqual(self.m._manager_idle_exit_seconds(), 90)
            os.environ["LLM_MANAGER_IDLE_EXIT_SECONDS"] = "0"
            self.assertEqual(self.m._manager_idle_exit_seconds(), 0)
        finally:
            (self.internal / "manager-settings.json").unlink(missing_ok=True)
            os.environ.pop("LLM_MANAGER_IDLE_EXIT_SECONDS", None)
            if old is not None:
                os.environ["LLM_MANAGER_IDLE_EXIT_SECONDS"] = old

    def test_idle_exit_due(self):
        # 画面も API の依頼も無いまま決めた秒が過ぎたら終わる。依頼の途中・0 秒の設定・Electron が居るときは終わらない
        m = self.m
        saved = (m.MANAGER_IDLE_EXIT_SECONDS, m.state["started_at"], m.state["last_activity"], m.electron_process_alive)
        try:
            m.electron_process_alive = lambda: False
            m.MANAGER_IDLE_EXIT_SECONDS = 60
            m.state["started_at"] = m.state["last_activity"] = time.monotonic() - 30
            self.assertIsNone(m.idle_exit_due())
            m.state["started_at"] = m.state["last_activity"] = time.monotonic() - 61
            self.assertGreaterEqual(m.idle_exit_due(), 60)
            m.electron_process_alive = lambda: True
            self.assertIsNone(m.idle_exit_due())
            m.electron_process_alive = lambda: False
            ms = m.model_state(MIXB)
            ms["inflight"] = 1
            self.assertIsNone(m.idle_exit_due())
            ms["inflight"] = 0
            self.assertIsNone(m.idle_exit_due())
            m.MANAGER_IDLE_EXIT_SECONDS = 0
            m.state["last_activity"] = time.monotonic() - 10_000
            self.assertIsNone(m.idle_exit_due())
        finally:
            m.MANAGER_IDLE_EXIT_SECONDS, m.state["started_at"], m.state["last_activity"], m.electron_process_alive = saved

    def test_no_remote_api(self):
        # このリポジトリでは遠隔 API（AWS）を扱わない
        self.assertFalse(hasattr(self.m, "start_remote"))
        self.assertNotIn("remote", self.m.status_snapshot())


if __name__ == "__main__":
    unittest.main()
