"""Runtime diagnostics tests with fake PortAudio endpoints.

These tests exercise device metadata, common-rate negotiation and callback
telemetry. They do not claim to test a physical microphone or a Windows driver.
"""
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import voice_reader.live_audio_diagnostics as runtime
from voice_reader.live_audio import PRESETS
from voice_reader.live_audio_diagnostics import (
    DiagnosticLiveVoiceEngine,
    candidate_sample_rates,
    callback_startup_timed_out,
    choose_common_sample_rate,
    list_diagnostic_audio_devices,
)


class FakePortAudio:
    def __init__(self, fail_input_rates=(), fail_output_rates=()):
        self.fail_input_rates = set(fail_input_rates)
        self.fail_output_rates = set(fail_output_rates)
        self.input_checks = []
        self.output_checks = []

    def check_input_settings(self, **kwargs):
        self.input_checks.append(kwargs["samplerate"])
        if kwargs["samplerate"] in self.fail_input_rates:
            raise RuntimeError("unsupported fake input rate")

    def check_output_settings(self, **kwargs):
        self.output_checks.append(kwargs["samplerate"])
        if kwargs["samplerate"] in self.fail_output_rates:
            raise RuntimeError("unsupported fake output rate")


class FakeStatus:
    input_overflow = True
    output_underflow = True

    def __str__(self):
        return "input overflow, output underflow"


class FakeDeviceBackend:
    default = type("Defaults", (), {"device": (0, 1)})()

    def query_devices(self):
        return [
            {
                "name": "USB Microphone",
                "max_input_channels": 1,
                "max_output_channels": 0,
                "default_samplerate": 44100.0,
                "hostapi": 0,
            },
            {
                "name": "CABLE Input (VB-Audio Virtual Cable)",
                "max_input_channels": 0,
                "max_output_channels": 2,
                "default_samplerate": 48000.0,
                "hostapi": 0,
            },
            {
                "name": "CABLE Output (VB-Audio Virtual Cable)",
                "max_input_channels": 2,
                "max_output_channels": 0,
                "default_samplerate": 48000.0,
                "hostapi": 0,
            },
        ]

    def query_hostapis(self):
        return [{"name": "Windows WASAPI"}]


def test_callback_startup_timeout():
    assert callback_startup_timed_out(None, 100.0) is False
    assert callback_startup_timed_out(10.0, 14.99) is False
    assert callback_startup_timed_out(10.0, 15.0) is True
    assert callback_startup_timed_out(10.0, 16.0) is True
    assert callback_startup_timed_out(20.0, 19.0) is False


def test_sample_rate_candidates():
    rates = candidate_sample_rates(44100.0, 48000.0)
    assert rates[:4] == [48000, 44100, 96000, 88200]
    assert len(rates) == len(set(rates))

    backend = FakePortAudio(fail_output_rates={48000})
    rate = choose_common_sample_rate(
        backend, 0, 1,
        {"default_samplerate": 48000},
        {"default_samplerate": 44100},
    )
    assert rate == 44100
    assert backend.input_checks[:2] == [48000, 44100]
    assert backend.output_checks[:2] == [48000, 44100]


def test_device_metadata():
    backend = FakeDeviceBackend()
    original = runtime._audio_libraries
    runtime._audio_libraries = lambda: (np, backend, {})
    try:
        devices = list_diagnostic_audio_devices()
    finally:
        runtime._audio_libraries = original

    assert len(devices) == 3
    assert devices[0]["hostapi_name"] == "Windows WASAPI"
    assert devices[0]["is_default_input"] is True
    assert devices[1]["is_default_output"] is True
    assert devices[2]["inputs"] == 2


def test_callback_telemetry_and_cable_readback():
    engine = DiagnosticLiveVoiceEngine()
    try:
        engine.configure("Обычный")
        rate = 48000
        time_axis = np.arange(960, dtype=np.float32) / rate
        source = (0.18 * np.sin(2 * np.pi * 220 * time_axis)).astype(np.float32)
        indata = source.reshape(-1, 1)
        outdata = np.zeros_like(indata)

        engine._callback(indata, outdata, len(source), None, FakeStatus())
        data = engine.diagnostics()
        assert data["callback_count"] == 1
        assert data["input_overflows"] == 1
        assert data["output_underflows"] == 1
        assert data["input_rms"] > 0.05
        assert data["output_rms"] > 0.001
        assert np.isfinite(outdata).all()

        engine._cable_callback(indata, len(source), None, None)
        data = engine.diagnostics()
        assert data["cable_callback_count"] == 1
        assert data["cable_rms"] > 0.05
        assert data["last_cable_signal_at"] is not None
        assert any("CABLE Output" in event for event in data["events"])
        report = engine.diagnostic_report()
        assert "VB-CABLE capture RMS/Peak" in report
        assert "does not verify Discord input settings" in report
    finally:
        engine.close()



def test_all_presets_produce_distinct_audio():
    sample_rate = 48000
    count = sample_rate * 2
    t = np.arange(count, dtype=np.float32) / sample_rate
    rng = np.random.default_rng(42)
    source = (
        0.045 * np.sin(2 * np.pi * 110 * t)
        + 0.055 * np.sin(2 * np.pi * 440 * t)
        + 0.020 * np.sin(2 * np.pi * 4200 * t)
        + rng.normal(0.0, 0.008, count).astype(np.float32)
    ).astype(np.float32)

    outputs = {}
    for preset in PRESETS:
        engine = DiagnosticLiveVoiceEngine()
        try:
            engine.configure(preset)
            output = engine.process_block(source)
            assert output.shape == source.shape, preset
            assert np.isfinite(output).all(), preset
            rms = float(np.sqrt(np.mean(np.square(output[-sample_rate:]))))
            assert rms > 0.001, (preset, f"silent/near-silent output: {rms:.6f}")
            outputs[preset] = output
        finally:
            engine.close()

    baseline = outputs["Обычный"]
    for preset, output in outputs.items():
        if preset == "Обычный":
            continue
        difference_rms = float(np.sqrt(np.mean(np.square(output - baseline))))
        assert difference_rms > 0.0005, (
            preset, f"preset did not measurably change the signal: {difference_rms:.6f}"
        )



class FakeStreamHandle:
    def __init__(self, active=False):
        self.active = active
        self.stop_called = False
        self.close_called = False

    def stop(self):
        self.stop_called = True
        self.active = False

    def close(self):
        self.close_called = True


def test_stale_stream_handles_are_closed_before_restart():
    engine = DiagnosticLiveVoiceEngine()
    main_stream = FakeStreamHandle(active=False)
    cable_monitor = FakeStreamHandle(active=True)
    try:
        engine._stream = main_stream
        engine._monitor_stream = cable_monitor
        engine._cable_monitor_available = True

        engine._discard_inactive_streams()

        assert engine._stream is None
        assert engine._monitor_stream is None
        assert main_stream.close_called
        assert cable_monitor.stop_called
        assert cable_monitor.close_called
        assert not engine._cable_monitor_available
    finally:
        engine.close()


def test_matching_of_multiple_virtual_cables():
    engine = DiagnosticLiveVoiceEngine()
    try:
        devices = [
            {
                "index": 4, "name": "CABLE-A Output (VB-Audio Cable A)",
                "inputs": 2, "outputs": 0, "hostapi": 0,
            },
            {
                "index": 5, "name": "CABLE-B Output (VB-Audio Cable B)",
                "inputs": 2, "outputs": 0, "hostapi": 0,
            },
            {
                "index": 6, "name": "CABLE Output (VB-Audio Virtual Cable)",
                "inputs": 2, "outputs": 0, "hostapi": 0,
            },
        ]
        cable_a = engine._find_paired_cable_capture(
            devices,
            {"name": "CABLE-A Input (VB-Audio Cable A)", "hostapi": 0},
        )
        standard = engine._find_paired_cable_capture(
            devices,
            {"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 0},
        )
        assert cable_a and cable_a["index"] == 4
        assert standard and standard["index"] == 6
        assert engine._find_paired_cable_capture(
            devices,
            {"name": "CABLE-A Input (VB-Audio Cable A)", "hostapi": 1},
        ) is None
    finally:
        engine.close()


def main():
    test_callback_startup_timeout()
    test_sample_rate_candidates()
    test_device_metadata()
    test_callback_telemetry_and_cable_readback()
    test_all_presets_produce_distinct_audio()
    test_stale_stream_handles_are_closed_before_restart()
    test_matching_of_multiple_virtual_cables()
    print(
        "PASS: common sample-rate negotiation, host-API device metadata, "
        "input/DSP output telemetry, PortAudio error counters, VB-CABLE readback metrics, "
        "non-silent distinct audio from every effect preset, and correct pairing for multiple VB-CABLE endpoints."
    )
    print("NOTE: hardware microphone, Windows driver and Discord tests require a real Windows host.")


if __name__ == "__main__":
    main()
