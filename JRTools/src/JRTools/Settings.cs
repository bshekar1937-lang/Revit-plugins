// Remembered choices: %APPDATA%\JR Tools\settings.txt, one key=value per line.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace JRTools
{
    public static class Settings
    {
        static Dictionary<string, string> _values;

        static string FilePath
        {
            get
            {
                return Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.ApplicationData), "JR Tools",
                    "settings.txt");
            }
        }

        static Dictionary<string, string> Values
        {
            get
            {
                if (_values != null)
                    return _values;
                _values = new Dictionary<string, string>();
                try
                {
                    if (File.Exists(FilePath))
                        foreach (string line in File.ReadAllLines(FilePath))
                        {
                            int at = line.IndexOf('=');
                            if (at > 0)
                                _values[line.Substring(0, at)] =
                                    Unescape(line.Substring(at + 1));
                        }
                }
                catch (Exception)
                {
                }
                return _values;
            }
        }

        public static string Get(string key, string fallback = "")
        {
            string value;
            return Values.TryGetValue(key, out value) ? value : fallback;
        }

        public static bool GetBool(string key, bool fallback)
        {
            string value;
            return Values.TryGetValue(key, out value) ? value == "1" : fallback;
        }

        public static int GetInt(string key, int fallback)
        {
            int value;
            return int.TryParse(Get(key, ""), out value) ? value : fallback;
        }

        public static List<string> GetList(string key, string separator)
        {
            return Get(key, "").Split(new[] { separator },
                StringSplitOptions.RemoveEmptyEntries).ToList();
        }

        public static void Set(string key, string value)
        {
            Values[key] = value ?? "";
        }

        public static void Set(string key, bool value)
        {
            Values[key] = value ? "1" : "0";
        }

        public static void Set(string key, int value)
        {
            Values[key] = value.ToString();
        }

        public static void SetList(string key, IEnumerable<string> values,
                                   string separator)
        {
            Values[key] = string.Join(separator, values);
        }

        public static void Save()
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
                File.WriteAllLines(FilePath, Values.OrderBy(p => p.Key)
                    .Select(p => p.Key + "=" + Escape(p.Value)));
            }
            catch (Exception)
            {
            }
        }

        static string Escape(string text)
        {
            return text.Replace("\\", "\\\\").Replace("\r", "")
                       .Replace("\n", "\\n");
        }

        static string Unescape(string text)
        {
            var sb = new System.Text.StringBuilder();
            for (int i = 0; i < text.Length; i++)
            {
                if (text[i] == '\\' && i + 1 < text.Length)
                {
                    i++;
                    sb.Append(text[i] == 'n' ? '\n' : text[i]);
                }
                else
                    sb.Append(text[i]);
            }
            return sb.ToString();
        }
    }
}
