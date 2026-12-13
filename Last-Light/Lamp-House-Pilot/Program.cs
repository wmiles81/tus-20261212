using ActionLibrary.DTOs;
using EmotionalAppraisal;
using EmotionalAppraisal.DTOs;
using GAIPS.Rage;
using RolePlayCharacter;
using SerializationUtilities;
using System.Text.Json;
using WellFormedNames;

if (args.Length != 1 || Directory.Exists(args[0]) || File.Exists(args[0]))
{
    Console.Error.WriteLine("Provide a new output directory for the simulated run.");
    return 2;
}

var output = Directory.CreateDirectory(args[0]);
var perry = new Resident("Perry", "DeliverBoundedCommission", "Roz", 3, 2, 5);
var roz = new Resident("Roz", "PreserveLucysMeaning", "Perry", 2, 6, 3);
const string RecognitionMemory = "LastEventId(Action-End,Roz,IdentifiesRecognition,Perry)";

var perryRules = new AssetStorage();
var rozRules = new AssetStorage();
var perryState = Create(perry, perryRules);
var rozState = Create(roz, rozRules);
AddAction(perryState, "CheckScope", "Owner", 3, $"{RecognitionMemory} = -1");
AddAction(perryState, "HandTimingBriefToKit", "Kit", 4, $"{RecognitionMemory} > -1");
AddAction(rozState, "VerifyManuscriptBoundary", "Perry", 3, $"{RecognitionMemory} = -1");
AddAction(rozState, "PreserveQuietReaction", "Perry", 4, $"{RecognitionMemory} > -1");

var moments = new List<object>();
var initial = Snapshot(perryState);
var delivery = EventHelper.ActionEnd("Owner", "DeliversBrief", "Perry");
perryState.Perceive(delivery);
rozState.Perceive(delivery);
moments.Add(new { Event = delivery.ToString(), Perry = Snapshot(perryState), Roz = Snapshot(rozState) });
perryState.Update();
rozState.Update();

var recognition = EventHelper.ActionEnd("Roz", "IdentifiesRecognition", "Perry");
perryState.Perceive(recognition);
rozState.Perceive(recognition);
moments.Add(new { Event = recognition.ToString(), Perry = Snapshot(perryState), Roz = Snapshot(rozState) });

var restoredPerry = Reopen(perryState, perry, perryRules, output);
var restoredRoz = Reopen(rozState, roz, rozRules, output);
RequireSameState(perryState, restoredPerry);
RequireSameState(rozState, restoredRoz);

var review = EventHelper.ActionEnd("Perry", "ReviewsExtract", "Roz");
restoredPerry.Perceive(review);
moments.Add(new { Event = review.ToString(), Perry = Snapshot(restoredPerry), Roz = Snapshot(restoredRoz) });
if (Snapshot(restoredPerry).Action != "HandTimingBriefToKit" ||
    initial.Action != "CheckScope" || restoredPerry.EventRecords.Count() != 3 ||
    restoredRoz.EventRecords.Count() != 2)
{
    throw new InvalidOperationException("Expected a memory-dependent handoff and isolated resident histories.");
}

var receipt = new
{
    Mode = "Simulated FAtiMA rule trial",
    Commission = "Last Light commission 01 / Claire and Lucy",
    InitialPerry = initial,
    Moments = moments,
    Persistence = "Perry and Roz were independently serialized and reloaded after the second event. Rules and identities were explicitly reapplied.",
    Boundary = "The three events and the available responses were authored test inputs. The run did not deliver a live commission or record an owner approval."
};
File.WriteAllText(Path.Combine(output.FullName, "receipt.json"),
    JsonSerializer.Serialize(receipt, new JsonSerializerOptions { WriteIndented = true }));
return 0;

static RolePlayCharacterAsset Create(Resident resident, AssetStorage rules)
{
    var character = new RolePlayCharacterAsset { CharacterName = (Name)resident.Name };
    character.LoadAssociatedAssets(rules);
    character.ActivateIdentity(new Identity((Name)resident.Name, (Name)"LampHouse", 1));
    character.AddOrUpdateGoal(new GoalDTO { Name = resident.Goal, Likelihood = 0.5f, Significance = 5 });
    character.UpdateBelief("Colleague(SELF)", resident.Colleague);
    AddAppraisal(character, "DeliversBrief", resident.Arrival);
    AddAppraisal(character, "IdentifiesRecognition", resident.Recognition);
    AddAppraisal(character, "ReviewsExtract", resident.Review);
    return character;
}

static void AddAppraisal(RolePlayCharacterAsset state, string action, int desirability)
{
    state.m_emotionalAppraisalAsset.AddOrUpdateAppraisalRule(new AppraisalRuleDTO
    {
        EventMatchingTemplate = (Name)$"Event(Action-End,*,{action},*)",
        AppraisalVariables = new AppraisalVariables(new List<AppraisalVariableDTO>
        {
            new() { Name = "Desirability", Value = Name.BuildName(desirability) }
        })
    });
}

static void AddAction(RolePlayCharacterAsset state, string action, string target, int priority, string condition)
{
    var asset = state.m_emotionalDecisionMakingAsset;
    var id = asset.AddActionRule(new ActionRuleDTO
    {
        Action = (Name)action, Target = (Name)target, Priority = Name.BuildName(priority)
    });
    asset.AddRuleCondition(id, condition);
}

static RolePlayCharacterAsset Reopen(RolePlayCharacterAsset state, Resident resident, AssetStorage rules, DirectoryInfo output)
{
    var path = Path.Combine(output.FullName, $"{resident.Name.ToLowerInvariant()}-checkpoint.json");
    File.WriteAllText(path, state.SerializeToJSON());
    using var file = File.OpenRead(path);
    var restored = (RolePlayCharacterAsset)new JSONSerializer().Deserialize(file, typeof(RolePlayCharacterAsset));
    state.m_emotionalAppraisalAsset.Save();
    state.m_emotionalDecisionMakingAsset.Save();
    restored.LoadAssociatedAssets(AssetStorage.FromJson(rules.ToJson()));
    restored.ActivateIdentity(new Identity((Name)resident.Name, (Name)"LampHouse", 1));
    return restored;
}

static void RequireSameState(RolePlayCharacterAsset before, RolePlayCharacterAsset after)
{
    if (JsonSerializer.Serialize(Snapshot(before)) != JsonSerializer.Serialize(Snapshot(after)))
        throw new InvalidOperationException($"FAtiMA state changed on reload for {before.CharacterName}.");
}

static ResidentSnapshot Snapshot(RolePlayCharacterAsset character)
{
    var strongest = character.GetStrongestActiveEmotion();
    return new ResidentSnapshot(character.CharacterName.ToString(), character.GetBeliefValue("Colleague(SELF)"),
        character.GetAllGoals().Single(), character.Mood, strongest?.EmotionType.ToString(), strongest?.Intensity,
        character.Decide().FirstOrDefault()?.Name.ToString(), character.EventRecords.Select(e => e.Event).ToArray());
}

record Resident(string Name, string Goal, string Colleague, int Arrival, int Recognition, int Review);
record ResidentSnapshot(string Resident, string Colleague, GoalDTO Goal, float Mood, string? Emotion,
    float? Intensity, string? Action, string[] Memory);
