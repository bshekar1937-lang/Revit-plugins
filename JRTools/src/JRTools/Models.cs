// Models: ACC cloud entries ("ACC|name|region|project guid|model guid") or
// .rvt file paths; opening them in the background (detached, never saved);
// loading / unloading their Revit links.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using Autodesk.Revit.ApplicationServices;
using Autodesk.Revit.DB;

namespace JRTools
{
    public static class ModelRef
    {
        public const string CloudPrefix = "ACC|";
        public static readonly string[] Regions =
            { "US", "EMEA", "AUS", "CAN", "DEU", "IND", "JPN", "GBR" };
        static readonly Regex GuidRe = new Regex(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            + "[0-9a-fA-F]{12}$");

        public static bool IsCloud(string entry)
        {
            return entry != null && entry.StartsWith(CloudPrefix);
        }

        /// <summary>(name, region, project, model)</summary>
        public static string[] Parts(string entry)
        {
            string[] p = entry.Split('|');
            return new[] { p[1], p[2], p[3], p[4] };
        }

        public static string Make(string name, string region, string project,
                                  string model)
        {
            return string.Join("|", "ACC", (name ?? "").Replace("|", "_"),
                               region, project, model);
        }

        public static string Name(string entry)
        {
            return IsCloud(entry) ? Parts(entry)[0]
                : Path.GetFileNameWithoutExtension(entry);
        }

        public static string Key(string entry)
        {
            if (IsCloud(entry))
                return "acc:" + Parts(entry)[3].ToLowerInvariant();
            try
            {
                return Path.GetFullPath(entry).ToLowerInvariant();
            }
            catch (Exception)
            {
                return entry.ToLowerInvariant();
            }
        }

        public static bool IsValidCloud(string entry)
        {
            return IsCloud(entry) && entry.Split('|').Length == 5;
        }

        public static string CloudEntry(Document doc)
        {
            try
            {
                if (!doc.IsModelInCloud || doc.IsLinked)
                    return null;
                ModelPath cloud = doc.GetCloudModelPath();
                return Make(doc.Title, cloud.Region,
                            cloud.GetProjectGUID().ToString(),
                            cloud.GetModelGUID().ToString());
            }
            catch (Exception)
            {
                return null;
            }
        }

        // ---- remembered ACC models -------------------------------------------
        public static List<string> SavedCloud(Application app)
        {
            var entries = Settings.GetList("cloud_models", ";;")
                .Where(IsValidCloud).ToList();
            var known = new HashSet<string>(entries.Select(Key));
            try
            {
                foreach (Document doc in app.Documents)
                {
                    string entry = CloudEntry(doc);
                    if (entry != null && known.Add(Key(entry)))
                        entries.Add(entry);
                }
            }
            catch (Exception)
            {
            }
            Settings.SetList("cloud_models", entries, ";;");
            Settings.Save();
            return entries.OrderBy(e => Parts(e)[0],
                                   StringComparer.OrdinalIgnoreCase).ToList();
        }

        public static void Remember(string entry)
        {
            var entries = Settings.GetList("cloud_models", ";;")
                .Where(e => IsValidCloud(e) && Key(e) != Key(entry)).ToList();
            entries.Add(entry);
            Settings.SetList("cloud_models", entries, ";;");
            Settings.Save();
        }

        // ---- Revit's cloud cache on this PC ------------------------------------
        public static List<string> CacheFolders(Application app)
        {
            var found = new List<string>();
            string root = Path.Combine(Environment.GetFolderPath(
                Environment.SpecialFolder.LocalApplicationData), "Autodesk",
                "Revit");
            if (!Directory.Exists(root))
                return found;
            string current = "";
            try
            {
                current = app.VersionNumber;
            }
            catch (Exception)
            {
            }
            var names = Directory.GetDirectories(root)
                .OrderBy(d => current != "" && d.Contains(current) ? 0 : 1)
                .ThenByDescending(d => d);
            foreach (string folder in names)
            {
                string cache = Path.Combine(folder, "CollaborationCache");
                if (Directory.Exists(cache))
                    found.Add(cache);
            }
            return found;
        }

        static string CachedName(string path)
        {
            try
            {
                string central = BasicFileInfo.Extract(path).CentralPath ?? "";
                string last = central.Replace('\\', '/').TrimEnd('/')
                    .Split('/').Last();
                if (last.EndsWith(".rvt", StringComparison.OrdinalIgnoreCase))
                    last = last.Substring(0, last.Length - 4);
                return last == "" ? null : last;
            }
            catch (Exception)
            {
                return null;
            }
        }

        public static List<string> CachedCloud(Application app)
        {
            var entries = new List<string>();
            var seen = new HashSet<string>();
            foreach (string root in CacheFolders(app))
            {
                try
                {
                    foreach (string user in Directory.GetDirectories(root))
                    foreach (string project in Directory.GetDirectories(user))
                    {
                        string projectId = Path.GetFileName(project);
                        if (!GuidRe.IsMatch(projectId))
                            continue;
                        foreach (string file in Directory.GetFiles(project,
                                                                   "*.rvt"))
                        {
                            string model = Path.GetFileNameWithoutExtension(file);
                            if (!GuidRe.IsMatch(model)
                                || !seen.Add(model.ToLowerInvariant()))
                                continue;
                            string name = CachedName(file)
                                ?? "Model " + model.Substring(0, 8);
                            entries.Add(Make(name, "?", projectId, model));
                        }
                    }
                }
                catch (Exception)
                {
                }
            }
            return entries.OrderBy(e => Parts(e)[0],
                                   StringComparer.OrdinalIgnoreCase).ToList();
        }

        // ---- ACC web link -> model ---------------------------------------------
        public static bool ParseAccLink(string link, out string project,
                                        out string folder)
        {
            string text = Uri.UnescapeDataString(Uri.UnescapeDataString(
                (link ?? "").Trim()));
            Match p = Regex.Match(text, "projects/(?:b\\.)?([0-9a-fA-F]{8}-"
                + "[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})");
            Match f = Regex.Match(text,
                "(urn:adsk\\.wipprod:fs\\.folder:co\\.[A-Za-z0-9_-]+)");
            project = p.Success ? p.Groups[1].Value.ToLowerInvariant() : null;
            folder = f.Success ? f.Groups[1].Value : null;
            return p.Success && f.Success;
        }

        /// <summary>Find an ACC model from its project + folder + name.
        /// Newer Revit asks ACC (GetCloudGUIDsByCloudModelInfo); older Revit
        /// looks in the cloud cache of models opened on this PC.</summary>
        public static string ResolveAcc(Application app, string projectId,
                                        string folderUrn, string name,
                                        out string reason)
        {
            reason = "not found";
            var method = app.GetType().GetMethod("GetCloudGUIDsByCloudModelInfo");
            string want = name.EndsWith(".rvt", StringComparison.OrdinalIgnoreCase)
                ? name.Substring(0, name.Length - 4) : name;
            if (method == null)
            {
                var hits = CachedCloud(app).Where(e => string.Equals(
                    Parts(e)[0], want, StringComparison.OrdinalIgnoreCase)).ToList();
                var same = hits.Where(e => string.Equals(Parts(e)[2], projectId,
                    StringComparison.OrdinalIgnoreCase)).ToList();
                hits = same.Count > 0 ? same : hits;
                if (hits.Count > 0)
                    return hits[0];
                reason = string.Format("This Revit ({0}) cannot look models up "
                    + "from an ACC link, and '{1}' has not been opened on this PC "
                    + "yet. Open it once from Revit Home - after that it is found "
                    + "automatically.", app.VersionName, want);
                return null;
            }
            var names = new List<string> { want + ".rvt", want };
            foreach (string region in Regions)
            foreach (string pid in new[] { "b." + projectId, projectId })
            foreach (string tryName in names)
            {
                object result;
                try
                {
                    result = method.Invoke(app, new object[]
                        { region, pid, folderUrn, tryName });
                }
                catch (Exception error)
                {
                    reason = (error.InnerException ?? error).Message;
                    continue;
                }
                string project = null, model = null;
                var dict = result as IDictionary;
                if (dict != null)
                {
                    var values = new List<string>();
                    foreach (DictionaryEntry pair in dict)
                    {
                        string k = ("" + pair.Key).ToLowerInvariant();
                        values.Add("" + pair.Value);
                        if (k.Contains("project")) project = "" + pair.Value;
                        else if (k.Contains("model")) model = "" + pair.Value;
                    }
                    if ((project == null || model == null) && values.Count == 2)
                    {
                        project = values[0];
                        model = values[1];
                    }
                }
                if (project != null && model != null
                    && !project.StartsWith("0000") && !model.StartsWith("0000"))
                    return Make(want, region, project, model);
            }
            return null;
        }
    }

    /// <summary>Opens models in the background once; reuses models already
    /// open in Revit (those are used as they are).</summary>
    public sealed class Opener
    {
        readonly Application _app;
        readonly Dictionary<string, Document> _alreadyOpen =
            new Dictionary<string, Document>();
        readonly Dictionary<string, Document> _opened =
            new Dictionary<string, Document>();

        public Opener(Application app)
        {
            _app = app;
            foreach (Document doc in app.Documents)
            {
                try
                {
                    if (doc.IsLinked)
                        continue;
                    string entry = ModelRef.CloudEntry(doc);
                    if (entry != null)
                        _alreadyOpen[ModelRef.Key(entry)] = doc;
                    else if (!string.IsNullOrEmpty(doc.PathName))
                        _alreadyOpen[ModelRef.Key(doc.PathName)] = doc;
                }
                catch (Exception)
                {
                }
            }
        }

        public Document Get(string entry, out bool ours)
        {
            Document doc;
            if (_alreadyOpen.TryGetValue(ModelRef.Key(entry), out doc))
            {
                ours = false;
                return doc;
            }
            ours = true;
            if (!_opened.TryGetValue(entry, out doc))
            {
                var watch = System.Diagnostics.Stopwatch.StartNew();
                using (new Quiet())
                    doc = OpenBackground(entry);
                _seconds[entry] = watch.Elapsed.TotalSeconds;
                _opened[entry] = doc;
            }
            return doc;
        }

        readonly Dictionary<string, double> _seconds = new Dictionary<string, double>();

        /// <summary>Seconds it took to open a model here (0 = already open).</summary>
        public double Seconds(string entry)
        {
            double s;
            return _seconds.TryGetValue(entry, out s) ? s : 0;
        }

        public bool IsOpen(string entry)
        {
            return _opened.ContainsKey(entry)
                   || _alreadyOpen.ContainsKey(ModelRef.Key(entry));
        }

        public void Close(string entry)
        {
            Document doc;
            if (_opened.TryGetValue(entry, out doc))
            {
                _opened.Remove(entry);
                try
                {
                    using (new Quiet())
                        doc.Close(false);       // never saved
                }
                catch (Exception)
                {
                }
            }
        }

        public void CloseAll()
        {
            foreach (string entry in _opened.Keys.ToList())
                Close(entry);
        }

        static void NoLinks(OpenOptions options)
        {
            // OpenOptions.DoNotLoadLinks is only in some Revit versions
            try
            {
                var prop = typeof(OpenOptions).GetProperty("DoNotLoadLinks");
                if (prop != null && prop.CanWrite)
                    prop.SetValue(options, true, null);
            }
            catch (Exception)
            {
            }
        }

        static OpenOptions Detached()
        {
            var options = new OpenOptions();
            NoLinks(options);
            options.Audit = false;
            options.DetachFromCentralOption =
                DetachFromCentralOption.DetachAndPreserveWorksets;
            options.SetOpenWorksetsConfiguration(new WorksetConfiguration(
                WorksetConfigurationOption.OpenAllWorksets));
            return options;
        }

        Document OpenBackground(string entry)
        {
            var plain = new OpenOptions();
            NoLinks(plain);
            plain.Audit = false;
            if (ModelRef.IsCloud(entry))
            {
                string[] p = ModelRef.Parts(entry);
                var regions = ModelRef.Regions.Where(r => r != p[1]).ToList();
                if (p[1] != "?")
                    regions.Insert(0, p[1]);
                Exception last = null;
                foreach (string region in regions)
                {
                    ModelPath where;
                    try
                    {
                        where = ModelPathUtils.ConvertCloudGUIDsToCloudPath(
                            region, new Guid(p[2]), new Guid(p[3]));
                    }
                    catch (Exception error)
                    {
                        last = error;
                        continue;
                    }
                    foreach (OpenOptions options in new[] { Detached(), plain })
                    {
                        try
                        {
                            Document doc = _app.OpenDocumentFile(where, options);
                            if (region != p[1])
                                ModelRef.Remember(ModelRef.Make(p[0], region,
                                                                p[2], p[3]));
                            return doc;
                        }
                        catch (Exception error)
                        {
                            last = error;
                        }
                    }
                }
                throw new Exception(string.Format("could not open '{0}' from "
                    + "ACC: {1}", p[0], last == null ? "?" : last.Message));
            }
            OpenOptions use = plain;
            try
            {
                if (BasicFileInfo.Extract(entry).IsWorkshared)
                    use = Detached();
            }
            catch (Exception)
            {
            }
            return _app.OpenDocumentFile(
                ModelPathUtils.ConvertUserVisiblePathToModelPath(entry), use);
        }
    }

    public static class Links
    {
        /// <summary>'ARCH.rvt : 2' or 'C:\x\ARCH.rvt' -> 'arch.rvt'</summary>
        public static string Key(string name)
        {
            name = (name ?? "").Replace('/', '\\').Split('\\').Last()
                .ToLowerInvariant();
            int at = name.IndexOf(".rvt", StringComparison.Ordinal);
            return (at >= 0 ? name.Substring(0, at + 4) : name).Trim();
        }

        static IEnumerable<RevitLinkType> TopLevel(Document doc)
        {
            foreach (RevitLinkType type in new FilteredElementCollector(doc)
                         .OfClass(typeof(RevitLinkType)))
            {
                bool nested = false;
                try
                {
                    nested = type.IsNestedLink;
                }
                catch (Exception)
                {
                }
                if (!nested)
                    yield return type;
            }
        }

        /// <summary>Top-level links: key -> display name, sorted.</summary>
        public static SortedDictionary<string, string> Of(Document doc)
        {
            var found = new SortedDictionary<string, string>();
            foreach (RevitLinkType type in TopLevel(doc))
            {
                string key = Key(type.Name);
                if (!found.ContainsKey(key))
                    found[key] = type.Name;
            }
            return found;
        }

        public static HashSet<string> Off()
        {
            return new HashSet<string>(Settings.GetList("links_off", "|"));
        }

        static bool IsLoaded(Document doc, RevitLinkType type)
        {
            try
            {
                return RevitLinkType.IsLoaded(doc, type.Id);
            }
            catch (Exception)
            {
                return false;
            }
        }

        static string ResultText(LinkLoadResult result)
        {
            try
            {
                return result.LoadResult.ToString();
            }
            catch (Exception)
            {
                return "not loaded";
            }
        }

        static bool LoadOne(Document doc, RevitLinkType type, List<string> log)
        {
            string reason = "";
            ExternalResourceReference cloud = null;
            try
            {
                if (!type.IsFromLocalPath())
                    cloud = type.GetExternalResourceReference(
                        ExternalResourceTypes.BuiltInExternalResourceTypes
                            .RevitLink);
            }
            catch (Exception)
            {
                cloud = null;
            }
            if (cloud != null)
            {
                try
                {
                    reason = ResultText(type.LoadFrom(cloud,
                                                      new WorksetConfiguration()));
                }
                catch (Exception error)
                {
                    reason = error.Message;
                }
                if (IsLoaded(doc, type))
                    return true;
            }
            try
            {
                reason = ResultText(type.Load());
            }
            catch (Exception error)
            {
                reason = error.Message;
            }
            if (IsLoaded(doc, type))
                return true;
            log.Add(string.Format("link '{0}' NOT loaded ({1}){2}", type.Name,
                reason, cloud != null
                    ? " - check you are signed in to Autodesk in Revit" : ""));
            return false;
        }

        /// <summary>Load every top-level link not in skip, unload the rest.
        /// Only on models opened here, which are closed without saving.</summary>
        public static List<string> Apply(Document doc, HashSet<string> skip,
                                         List<string> log)
        {
            var loaded = new List<string>();
            foreach (RevitLinkType type in TopLevel(doc).ToList())
            {
                string name = type.Name;
                if (!skip.Contains(Key(name)))
                {
                    if (IsLoaded(doc, type) || LoadOne(doc, type, log))
                        loaded.Add(name);
                }
                else if (IsLoaded(doc, type))
                {
                    try
                    {
                        type.Unload(null);
                    }
                    catch (Exception error)
                    {
                        log.Add(string.Format("link '{0}' could not be unloaded "
                            + "(it will show on the sheets): {1}", name,
                            error.Message));
                    }
                }
            }
            return loaded;
        }

        public static string Summary(Document doc, HashSet<string> skip)
        {
            var links = Of(doc);
            if (links.Count == 0)
                return "none in this model";
            var off = links.Where(p => skip.Contains(p.Key))
                .Select(p => p.Value).ToList();
            if (off.Count == 0)
                return string.Format("all {0} loaded", links.Count);
            return string.Format("{0} of {1} loaded (not: {2})",
                links.Count - off.Count, links.Count, string.Join(", ", off));
        }

        /// <summary>Short discipline tag for a link name.</summary>
        public static string Tag(string name)
        {
            string upper = (name ?? "").ToUpperInvariant();
            var table = new[]
            {
                new[] { "ARCH", "-ARC", "ARCH", "-AR-" },
                new[] { "STR", "-STR", "-ST-", "STRUCT" },
                new[] { "MECH", "-ME-", "MECH", "-HVAC", "-MEP" },
                new[] { "PLUMB", "-PL-", "PLUMB", "-PH-" },
                new[] { "ELEC", "-EL-", "ELEC" },
                new[] { "FIRE", "-FP-", "-FR-", "FIRE" },
                new[] { "COORD", "COORD", "-CO-" },
                new[] { "CIVIL", "CIVIL", "-CI-", "-CV-" }
            };
            foreach (string[] row in table)
                for (int i = 1; i < row.Length; i++)
                    if (upper.Contains(row[i]))
                        return row[0];
            return "LINK";
        }
    }
}
