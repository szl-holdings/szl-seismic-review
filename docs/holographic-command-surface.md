# Holographic command surface

The `/command` route combines the existing read-only agency feeds into one interactive surface.

It renders a browser canvas globe with two evidence layers. Hazard reports come from GDACS, NASA EONET and IFRC GO. Earthquake reports come from USGS, JMA and IGP. The source register remains available through the existing `/hazards` and `/live` routes.

The attention layer uses a 15-degree cell grid and an exponential recency weight. Earthquake records receive a documented multiplier because the observatory is intended to prioritize seismic attention. The result is an experimental 72-hour observed-reporting intensity baseline. It is exposed as a research signal and does not claim a validated disaster prediction.

The connected-organ panel links the command surface to the public SZL Living Anatomy Space, SZL Second Brain Space, Khipu GGUF model and anatomy tutor adapter. The page reports these as linked assets. It does not imply that a remote model was invoked or that a medical conclusion was generated.

## Runtime contract

`/api/command/observatory` returns the six source states, mapped points, the attention zones, and the connected-organ manifest. Each source retains its retrieval timestamp and agency URL.

The local runtime can use Kimi through Ollama when `SZL_BRAIN_ENDPOINT` is configured. The public Space remains read-only and does not depend on a workstation process.

A future forecast adapter should be trained from a time-indexed, source-bound history with a held-out geographic and temporal evaluation. A run is eligible for deployment only after the run receipt, data hashes, calibration results, and failure behavior are recorded. The current baseline remains the fallback until that evidence exists.

## Candidate estate assets

- `SZLHOLDINGS/SZL-Khipu-1.5B-GGUF` for local governed reasoning.
- `SZLHOLDINGS/anatomy-tutor-r1` for the anatomy adapter candidate.
- `SZLHOLDINGS/anatomy-alive-harness` for anatomy evaluation data.
- `SZLHOLDINGS/szl-second-brain-inrepo` and `SZLHOLDINGS/high-value-systems-corpus-v1` for source-grounded memory evaluation.
- `SZLHOLDINGS/living-anatomy` and `SZLHOLDINGS/szl-energy-hologram` for interactive visual references.

These are public links selected from the SZLHOLDINGS estate and are shown as integration candidates. The route keeps their role and status explicit so a visual link is not confused with a completed model invocation or a training receipt.