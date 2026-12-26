import json
from pathlib import Path
import subprocess
import struct
import sys
import tempfile
import unittest

CLI = Path(__file__).with_name("channel_ident_audit.py")


def cli(*args):
    return subprocess.run([sys.executable, str(CLI), *map(str, args)],
                          capture_output=True, text=True)


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *map(str,args)],
                   check=True, capture_output=True)


class Roundtrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.temp.name)
        cls.ref = cls.d / "reference.wav"
        res = cli("generate", cls.ref, "--layout", "5.1")
        if res.returncode:
            raise RuntimeError(res.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def verify(self, path, expected, *, layout="5.1", extra=()):
        p = cli("audit", path, "--layout", layout, *extra)
        self.assertEqual(p.returncode, expected, p.stderr + p.stdout)
        return json.loads(p.stdout)

    def transcode(self, name, *args):
        out = self.d / name
        ff("-i", self.ref, *args, out)
        return out

    def test_reference_and_no_overwrite(self):
        self.assertTrue(self.verify(self.ref, 0)["pass"])
        before = self.ref.read_bytes()
        self.assertEqual(cli("generate", self.ref, "--layout", "5.1").returncode, 2)
        self.assertEqual(before, self.ref.read_bytes())

    def test_aac_codec_roundtrip(self):
        out = self.transcode("aac.m4a", "-c:a", "aac", "-b:a", "384k")
        self.assertTrue(self.verify(out, 0)["pass"])

    def test_swap_fl_fc_same_metadata(self):
        out = self.transcode("swap.wav", "-af", "pan=5.1|c0=c2|c1=c1|c2=c0|c3=c3|c4=c4|c5=c5")
        report = self.verify(out, 1)
        self.assertEqual(report["decoded_layout"], "5.1")
        self.assertEqual([r["expected"] for r in report["rows"] if not r["pass"]], ["FL","FC"])
        self.assertEqual(report["rows"][0]["strongest"], "FC")
        self.assertEqual(report["rows"][2]["strongest"], "FL")

    def test_leakage_and_silent_channel(self):
        out = self.transcode("leak.wav", "-af", "pan=5.1|c0=c0|c1=c1+0.5*c0|c2=c2|c3=0*c3|c4=c4|c5=c5")
        report = self.verify(out, 1)
        self.assertEqual([r["expected"] for r in report["rows"] if not r["pass"]], ["FL","LFE"])
        self.assertIsNone(report["rows"][3]["strongest"])
        self.assertGreater(report["rows"][0]["rms_dbfs"]["FR"], -30)

    def test_downmix(self):
        out = self.transcode("stereo.wav", "-ac", "2")
        report = self.verify(out, 1)
        self.assertEqual(report["decoded_channels"], 2)
        self.assertEqual(report["rows"], [])

    def test_truncated(self):
        out = self.transcode("short.wav", "-t", "10")
        self.assertIn("12 seconds", self.verify(out, 1)["reason"])

    def test_side_layout(self):
        out = self.d / "side.wav"
        gen = cli("generate", out, "--layout","5.1(side)")
        self.assertEqual(gen.returncode, 0, gen.stderr)
        report = self.verify(out, 0, layout="5.1(side)")
        self.assertEqual(report["rows"][-2]["expected"], "SL")
        self.assertEqual(self.verify(out, 1)["decoded_layout"], "5.1(side)")

    def test_retag_same_pcm_payload(self):
        # Reference WAV uses WAVE_FORMAT_EXTENSIBLE. Change only dwChannelMask
        # from FL+FR+FC+LFE+BL+BR to FL+FR+FC+LFE+SL+SR.
        data = bytearray(self.ref.read_bytes())
        pos = 12
        while pos + 8 <= len(data):
            tag, size = struct.unpack_from("<4sI", data, pos)
            if tag == b"fmt ":
                self.assertGreaterEqual(size, 40)
                self.assertEqual(struct.unpack_from("<H", data, pos+8)[0], 0xfffe)
                self.assertEqual(struct.unpack_from("<I", data, pos+8+20)[0], 0x3f)
                before = bytes(data)
                struct.pack_into("<I", data, pos+8+20, 0x60f)
                self.assertEqual(before[:pos+8+20], data[:pos+8+20])
                self.assertEqual(before[pos+8+24:], data[pos+8+24:])
                break
            pos += 8 + size + size % 2
        else:
            self.fail("format chunk missing")
        out = self.d / "retag.wav"
        out.write_bytes(data)
        report = self.verify(out, 1)
        self.assertEqual(report["decoded_layout"], "5.1(side)")
        self.assertEqual(report["rows"], [])

    def test_stream_selection_and_invalid_parameters(self):
        self.assertEqual(cli("audit", self.ref, "--layout", "5.1", "--audio-stream", "1").returncode, 2)
        self.assertEqual(cli("audit", self.ref, "--layout", "5.1", "--isolation-db", "nan").returncode, 2)


if __name__ == "__main__":
    unittest.main()
