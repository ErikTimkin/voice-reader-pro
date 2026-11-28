# Live Voice Changer

Live Voice Changer is a separate microphone-to-virtual-cable path. It does not use
the Discord bot or the Text TTS speech-generation engine.

## Audio route

Physical microphone
-> Windows / PortAudio capture
-> DSP effects (pitch, EQ, distortion, radio filtering, compression)
-> PortAudio playback
-> VB-CABLE "CABLE Input"
-> VB-CABLE "CABLE Output" capture endpoint
-> Discord microphone input

The app selects CABLE Input as a playback device. Discord must select the paired
CABLE Output recording endpoint as its microphone.

## Setup

1. Install VB-CABLE only from the official https://vb-audio.com/Cable/ website.
2. Restart Windows or at least restart audio applications after the driver installation.
3. Open Live Voice Changer and select the physical microphone.
4. Select CABLE Input as the output device.
5. Select the microphone and CABLE Input entries that show the same Host API in square brackets (for example, both Windows WASAPI). Windows can expose the same endpoint several times through MME, DirectSound and WASAPI; do not mix these entries in one duplex stream.
6. In Discord, open User Settings -> Voice & Video -> Input Device and choose CABLE Output.
7. Speak and check all three meters in the app: microphone input, DSP output buffer and CABLE Output read-back.

Do not choose your physical speakers as the output. That can create feedback if
the microphone hears the speakers.

## Understanding the diagnostics

- Microphone input measures samples captured from the selected physical microphone.
- DSP -> PortAudio output measures the samples written into the output callback buffer. It proves that the DSP produced data, but by itself it does not prove that the Windows driver or VB-CABLE received it.
- CABLE Output read-back is an additional capture stream opened on the paired VB-CABLE recording endpoint. A non-zero meter confirms that audio is present at that virtual-cable endpoint.
- Discord is a separate application. The cable read-back does not prove Discord has selected CABLE Output or that Discord is transmitting it to a voice channel.
- Callback, overflow, underflow and processing-time values help distinguish an idle microphone from driver starvation and DSP errors.

If the read-back monitor cannot be opened (for example, because the driver/API
does not permit a second capture client), the UI explicitly reports that VB-CABLE
reception is not verified. Do not treat the DSP output meter as a substitute.

## Troubleshooting

- Microphone meter stays at zero: check the physical microphone selection, Windows microphone privacy permissions, hardware mute and input level.
- Microphone works but DSP output is zero: inspect the callback error field and switch temporarily to the Ordinary preset.
- DSP output has a level but CABLE Output is silent: check that the output is CABLE Input, the matching Host API is selected, the VB-CABLE driver is enabled, and Windows has not muted the device.
- The stream will not start: use the same Host API for input and output and try another exposed pair (for example, both WASAPI instead of both MME).
- Discord receives no audio: select CABLE Output in Discord, verify the input level there, and temporarily turn off Discord noise suppression/automatic gain if it suppresses the processed voice.
- Crackling or dropouts: close other apps using exclusive audio mode, use a shared-mode Windows endpoint, and check the PortAudio underflow/overflow counters.

## Latency and verification limits

The UI reports the DSP callback processing time separately from the stream and
system latency. It does not label DSP processing time as total
microphone-to-Discord latency. The Windows audio engine, driver buffers,
VB-CABLE and Discord all contribute additional delay.

The automated tests use deterministic signals and fake device metadata.
GitHub-hosted CI does not have the user's physical microphone, VB-CABLE driver
or Discord session. Final end-to-end verification still requires a Windows
10/11 machine with VB-CABLE installed.
