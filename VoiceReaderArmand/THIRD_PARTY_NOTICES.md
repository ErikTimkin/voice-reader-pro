# Third-party notices

## TeraTTSv2

The optional local speech model is TeraTTSv2 by TeraSpace. Product-facing attribution: **“Text-to-speech powered by TeraTTSv2 by TeraSpace.”** The model uses an Open RAIL-M license with an additional commercial attribution condition. When redistributing the model, include both upstream license files, preserve upstream notices, identify modifications, and comply with the upstream use restrictions. The voice preparation script retains `LICENSE`, `LICENSE-OPENRAIL`, and the upstream `RUACCENT_NOTICE.txt` in the model directory.

Official model page: https://huggingface.co/TeraSpace/TeraTTSv2

Armand applies one source modification to `teratts_ruaccent.py`: the two optional `AutoTokenizer` imports are moved from module scope into the neural-only classes. The application uses RUAccent dictionary mode, so this avoids importing the tokenizer stack without changing the dictionary-mode path. The exact upstream revision and the modification notice are recorded alongside the downloaded model.

## RUAccent

TeraTTSv2 includes a RUAccent-derived Russian stress annotator and its own notice. Its upstream notice and license must remain bundled with the model assets.
