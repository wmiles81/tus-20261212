# Lamp House FAtiMA pilot

This is a local rule trial for Perry and Roz. It runs three authored events, reloads the two resident states before the third event, and writes a receipt and two checkpoints. The events represent a simulated commission. The harness has no live inbox, language model, or FilmCraft control.

## Coltrane result · 13 December 2026

**Passed.** A new run reproduced the [handoff receipt](../../sessions/2026-12-13_tus-coltrane-handoff_v1/pilot-evidence/receipt.json) and both resident checkpoints byte for byte. A second process loaded the saved characters before receiving any events, reapplied the authored rules and identities, and checked both snapshots against the receipt before and after Perry's private review.

| What Roz did in the simulation | Perry's decision after review |
| --- | --- |
| Identified the moment Claire understands Lucy | Hand the timing brief to Kit |
| Confirmed the page number instead | Check the scope |

In both cases Perry had three events with the same participants and timing. Roz chose to protect the quiet reaction. She retained two memories, while the private review appeared only in Perry's history. The verifier also rejected a swapped checkpoint and an altered decision in a test receipt. [Comparison with both histories](Coltrane-Recall_v1.json)

The pilot rules supply the event names and available actions. For the actual assignment, follow [Perry and Roz's subagent work record](../Claire-and-Lucy/README.md). The workers use the production brief and handoffs as their work history.

## Repeat on Coltrane

Run from the TUS repository root. The active checkout at `/Volumes/OQP-Mirror/Software/General/FAtiMA-Toolkit` and the archived build checkout both reported revision `56b7cbd992f953cfe21a7b12cb1a0e6cdf6ccf9f`. Only the archived copy had compiled assemblies. Its `RolePlayCharacter.dll` SHA-256 was `2865f280bc994cc2dd27683fb85c03bb1c11e72082830d2b4ace7111f14e5d4a`.

The default SDK was 7.0.203. This run used Homebrew SDK 9.0.115 with a temporary target override for both restore and compilation. The project defaults to .NET 10.

```sh
pilot_sdk=/opt/homebrew/opt/dotnet@9/libexec/dotnet
pilot_lib='/Volumes/OQP-Mirror/Software/General/_Archive-consolidation-2026-08/FAtiMA-Toolkit copy/Binaries/FAtiMA-Engine/netstandard2.0'
pilot_tmp=$(mktemp -d /private/tmp/lamp-house-coltrane.XXXXXXXX)
"$pilot_sdk" msbuild -restore Last-Light/Lamp-House-Pilot/LampHousePilot.csproj \
  -p:TargetFramework=net9.0 -p:FatimaBinaryDirectory="$pilot_lib" \
  -p:ArtifactsPath="$pilot_tmp/build"
pilot_app="$pilot_tmp/build/bin/LampHousePilot/debug/LampHousePilot.dll"
"$pilot_sdk" "$pilot_app" "$pilot_tmp/run"
diff -qr sessions/2026-12-13_tus-coltrane-handoff_v1/pilot-evidence "$pilot_tmp/run"
"$pilot_sdk" "$pilot_app" --verify "$pilot_tmp/run"
```

The comparison prints as JSON on success. The verifier reads an existing trial directory and writes no files.

## Default .NET 10 build

Run from this pilot folder with the directory containing the compiled FAtiMA role-play assemblies and their dependencies, and a new output directory.

```sh
dotnet run --project LampHousePilot.csproj \
  -p:FatimaBinaryDirectory=/path/to/FAtiMA-Engine/netstandard2.0 \
  -- /path/to/new-run
```

An alternate build accepts `-p:FatimaRoot=/path/to/FAtiMA-Toolkit` and uses the toolkit project reference. On the source Mac, checkout `56b7cbd9` required explicit references in a temporary copy of `RolePlayCharacter.csproj` for WellFormedNames, AutobiographicMemory, ActionLibrary, Conditions, and SerializationUtilities. The pilot was then run successfully via the compiled assembly directory. Prefer Coltrane's existing build if it supplies the required assemblies.
