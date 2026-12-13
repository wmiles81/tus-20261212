# Lamp House FAtiMA pilot

This is a local rule trial for Perry and Roz. It runs three authored events, reloads the two resident states before the third event, and writes a receipt and two checkpoints. The events represent a simulated commission. The harness has no live inbox, language model, or FilmCraft control.

Run with a .NET 10 SDK, the directory containing the compiled FAtiMA role-play assemblies and their dependencies, and a new output directory.

```sh
dotnet run --project LampHousePilot.csproj \
  -p:FatimaBinaryDirectory=/path/to/FAtiMA-Engine/netstandard2.0 \
  -- /path/to/new-run
```

An alternate build accepts `-p:FatimaRoot=/path/to/FAtiMA-Toolkit` and uses the toolkit project reference. On the source Mac, checkout `56b7cbd9` required explicit references in a temporary copy of `RolePlayCharacter.csproj` for WellFormedNames, AutobiographicMemory, ActionLibrary, Conditions, and SerializationUtilities. The pilot was then run successfully via the compiled assembly directory. Prefer Coltrane's existing build if it supplies the required assemblies.
