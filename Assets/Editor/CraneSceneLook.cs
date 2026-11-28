#if UNITY_EDITOR
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.HighDefinition;

/// <summary>The Roboboat Course's look, batch mode:
/// <c>-executeMethod CraneSceneLook.DoubleSided</c> extracts the course models' materials (delivery boats, tents,
/// light stands) next to each model and makes them double-sided, so signs, canopies and panels show from behind;
/// <c>-executeMethod CraneSceneLook.Lighting</c> gives the scene's EnvironmentVolume its own profile (a copy of what
/// it had plus: more indirect diffuse so shaded faces are not black, a slightly cool white balance, no screen-space
/// reflections (their screen-edge cutoff drew a hard seam across the water), a light blue haze, a little more
/// saturation) and the sun a neutral filter colour.</summary>
public static class CraneSceneLook {
    const string Scene = "Assets/Scenes/Roboboat Course.unity";
    static readonly string[] Models = {
        "Assets/Models/roboboat_course/YellowDeliveryBoat.obj", "Assets/Models/roboboat_course/BlackDeliveryBoat.obj",
        "Assets/Models/roboboat_course/green_light_stand.obj", "Assets/Models/roboboat_course/red_light_stand.obj",
        "Assets/Models/environment/Tent.obj"
    };

    public static void DoubleSided() {
        int n = 0;
        foreach (string model in Models) {
            string dir = Path.Combine(Path.GetDirectoryName(model), "Materials", Path.GetFileNameWithoutExtension(model));
            Directory.CreateDirectory(dir);
            foreach (var mat in AssetDatabase.LoadAllAssetsAtPath(model).OfType<Material>().ToArray()) {
                string path = Path.Combine(dir, Sanitize(mat.name) + ".mat").Replace('\\', '/');
                string error = AssetDatabase.ExtractAsset(mat, path);
                if (!string.IsNullOrEmpty(error)) Debug.LogWarning($"CRANE_SCENE_LOOK extract {model} {mat.name}: {error}");
                AssetDatabase.WriteImportSettingsIfDirty(model);
            }
            AssetDatabase.ImportAsset(model, ImportAssetOptions.ForceUpdate);
            foreach (string guid in AssetDatabase.FindAssets("t:Material", new[] { dir })) {
                var m = AssetDatabase.LoadAssetAtPath<Material>(AssetDatabase.GUIDToAssetPath(guid));
                if (m.HasProperty("_DoubleSidedEnable")) {
                    m.SetFloat("_DoubleSidedEnable", 1f);
                    m.SetFloat("_DoubleSidedNormalMode", 1f);   // mirror: the back face lights as the front
                    HDMaterial.ValidateMaterial(m);
                    EditorUtility.SetDirty(m);
                    n++;
                }
            }
        }
        AssetDatabase.SaveAssets();
        Debug.Log($"CRANE_SCENE_LOOK double_sided materials={n}");
    }

    static string Sanitize(string s) => string.Concat(s.Select(c => Path.GetInvalidFileNameChars().Contains(c) ? '_' : c));

    public static void Lighting() {
        var scene = EditorSceneManager.OpenScene(Scene);
        var volume = GameObject.Find("EnvironmentVolume").GetComponent<Volume>();
        const string path = "Assets/Settings/RoboboatCourseVolume.asset";
        var old = AssetDatabase.LoadAssetAtPath<VolumeProfile>(path);
        if (old != null) AssetDatabase.DeleteAsset(path);
        // always from the scene's original profile (HDRP's LookDev one), never from this profile's previous build
        var source = AssetDatabase.LoadAssetAtPath<VolumeProfile>("Assets/Settings/HDRPDefaultResources/DefaultLookDevProfile.asset");
        var profile = ScriptableObject.CreateInstance<VolumeProfile>();
        AssetDatabase.CreateAsset(profile, path);
        if (source != null)
            foreach (var c in source.components) {
                var copy = Object.Instantiate(c);
                copy.name = c.name;
                profile.components.Add(copy);
                AssetDatabase.AddObjectToAsset(copy, profile);
            }

        T Get<T>() where T : VolumeComponent {
            if (!profile.TryGet(out T c)) { c = profile.Add<T>(); AssetDatabase.AddObjectToAsset(c, profile); }
            c.active = true;
            return c;
        }
        // shaded faces rendered black: the ambient probe must come from the sky, updated live
        var env = Get<VisualEnvironment>();
        env.skyAmbientMode.Override(SkyAmbientMode.Dynamic);
        // the sky's dynamic ambient fills the shadows by itself: no extra indirect boost (it flattened every shadow)
        var indirect = Get<IndirectLightingController>();
        indirect.indirectDiffuseLightingMultiplier.Override(1f);
        var white = Get<WhiteBalance>();
        white.temperature.Override(-3f);
        white.tint.Override(0f);
        var ssr = Get<ScreenSpaceReflection>();
        ssr.enabled.Override(false);
        var fog = Get<Fog>();
        fog.enabled.Override(true);
        fog.meanFreePath.Override(5000f);               // only the far shore hazes
        fog.baseHeight.Override(0f);
        fog.maximumHeight.Override(60f);
        fog.tint.Override(new Color(0.88f, 0.93f, 1f));
        var color = Get<ColorAdjustments>();
        color.saturation.Override(-4f);                 // ACES already lifts saturation
        color.contrast.Override(8f);
        var tone = Get<Tonemapping>();                  // filmic: deep, soft shadows and rolled-off highlights
        tone.mode.Override(TonemappingMode.ACES);
        var contact = Get<ContactShadows>();            // objects sit on surfaces (the buoys on the water, the tents)
        contact.enable.Override(true);
        contact.length.Override(0.25f);
        contact.opacity.Override(0.9f);
        var micro = Get<MicroShadowing>();
        micro.enable.Override(true);
        micro.opacity.Override(1f);
        var ao = Get<ScreenSpaceAmbientOcclusion>();    // depth in the creases the ambient light now reaches
        ao.intensity.Override(1.2f);
        ao.radius.Override(1.5f);
        var shadows = Get<HDShadowSettings>();
        shadows.maxShadowDistance.Override(180f);
        EditorUtility.SetDirty(profile);
        volume.sharedProfile = profile;

        var sun = GameObject.Find("Sun").GetComponent<Light>();
        sun.color = Color.white;                       // its warm filter on top of 6570 K gave every scene a beige cast
        EditorUtility.SetDirty(sun);
        AssetDatabase.SaveAssets();
        EditorSceneManager.MarkSceneDirty(scene);
        EditorSceneManager.SaveScene(scene);
        Debug.Log($"CRANE_SCENE_LOOK lighting profile={path} components={profile.components.Count}");
    }
}
#endif
