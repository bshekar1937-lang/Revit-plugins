// The job file written by core.py and the result file it reads back.
// No Revit API here.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;

namespace RevitJobs
{
    /// <summary>A file (Path) or an ACC cloud model (the three ids).</summary>
    [DataContract]
    public class Model
    {
        [DataMember(Name = "name")] public string Name;
        [DataMember(Name = "path")] public string Path = "";
        [DataMember(Name = "region")] public string Region = "";
        [DataMember(Name = "project")] public string Project = "";
        [DataMember(Name = "model")] public string Id = "";

        public bool IsCloud => !string.IsNullOrEmpty(Id);
        public string Label => IsCloud ? Name : Path;
        public string Title => System.IO.Path.GetFileNameWithoutExtension(
            Label.Substring(Label.LastIndexOfAny(new[] { '/', '\\' }) + 1));
    }

    [DataContract]
    public class Job
    {
        [DataMember(Name = "models")] public List<Model> Models;
        [DataMember(Name = "tasks")] public List<string> Tasks;
        [DataMember(Name = "output")] public string Output;
        [DataMember(Name = "stamp")] public string Stamp;
        [DataMember(Name = "result_file")] public string ResultFile;

        public static Job Load(string path)
        {
            using (var stream = File.OpenRead(path))
                return (Job)new DataContractJsonSerializer(typeof(Job))
                    .ReadObject(stream);
        }

        /// <summary>New folder per model and run: nothing is overwritten.</summary>
        public string CreateOutputFolder(Model model)
        {
            var name = Names.Safe(model.Title);
            var start = Path.Combine(Output, name, Stamp);
            var folder = start;
            for (var number = 2; Directory.Exists(folder); number++)
                folder = start + " (" + number + ")";
            Directory.CreateDirectory(folder);
            return folder;
        }
    }

    [DataContract]
    public class Result
    {
        [DataMember(Name = "finished")] public bool Finished;
        [DataMember(Name = "error")] public string Error = "";
        [DataMember(Name = "current")] public string Current = "";
        [DataMember(Name = "models")]
        public List<ModelResult> Models = new List<ModelResult>();

        public void Save(string path) => JsonFile.Save(path, this);
    }

    public static class JsonFile
    {
        public static void Save<T>(string path, T value)
        {
            // Written beside the old file and swapped in, so the app never
            // reads half a file. It may be reading: then try again shortly.
            for (var attempt = 0; ; attempt++)
            {
                try
                {
                    using (var stream = File.Create(path + ".tmp"))
                        new DataContractJsonSerializer(typeof(T))
                            .WriteObject(stream, value);
                    if (File.Exists(path)) File.Replace(path + ".tmp", path, null);
                    else File.Move(path + ".tmp", path);
                    return;
                }
                catch (IOException) when (attempt < 40)
                {
                    System.Threading.Thread.Sleep(50);
                }
            }
        }
    }

    [DataContract]
    public class ModelResult
    {
        public Model Model;         // not written to the file
        [DataMember(Name = "path")] public string Path;
        [DataMember(Name = "error")] public string Error = "";
        [DataMember(Name = "output")] public string Output = "";
        [DataMember(Name = "steps")] public List<Step> Steps = new List<Step>();
        [DataMember(Name = "notes")] public List<string> Notes = new List<string>();
    }

    [DataContract]
    public class Step
    {
        [DataMember(Name = "task")] public string Task;
        [DataMember(Name = "status")] public string Status = "ok";
        [DataMember(Name = "message")] public string Message = "";
        [DataMember(Name = "problems")]
        public List<string> Problems = new List<string>();
    }

    public static class Names
    {
        // Listed here because the .NET list differs between systems.
        private const string Forbidden = "\\/:*?\"<>|";

        /// <summary>Text usable as a Windows file or folder name.</summary>
        public static string Safe(string text)
        {
            var name = new string(text.Select(c =>
                c < 32 || Forbidden.IndexOf(c) >= 0 ? '_' : c).ToArray());
            name = name.Trim(' ', '.');
            if (name.Length > 80) name = name.Substring(0, 80).Trim(' ', '.');
            return name.Length == 0 ? "unnamed" : name;
        }

        /// <summary>As Safe, but never the same name twice.</summary>
        public static string Unique(string text, HashSet<string> used)
        {
            var start = Safe(text);
            var name = start;
            for (var number = 2; !used.Add(name.ToLowerInvariant()); number++)
                name = start + " (" + number + ")";
            return name;
        }
    }
}
