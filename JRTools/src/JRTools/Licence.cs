// Licence state on this PC: the product key the user entered, the day it
// was first activated here and the last day JR Tools was used (to notice a
// PC clock set back). Stored twice - in the registry (HKCU\Software\JR Tools)
// and in %LOCALAPPDATA%\JR Tools\licence.dat - each record sealed with an
// HMAC so it cannot be edited by hand. The earliest activation wins, and
// each key's first activation day is remembered separately, so entering
// the same key again does not restart its days. Uninstalling keeps it.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using Microsoft.Win32;

namespace JRTools.Licensing
{
    public sealed class LicenceStatus
    {
        public bool Valid;
        public string Message;          // one line for the user
        public LicenceKey Key;
        public string KeyText;
        public DateTime? Expires;       // null = never
        public int DaysLeft
        {
            get
            {
                return Expires.HasValue
                    ? Math.Max(0, (int)(Expires.Value.Date - DateTime.Today)
                                   .TotalDays + 1)
                    : int.MaxValue;
            }
        }
    }

    public static class Licence
    {
        // Public half of the signing key (the private half is only in the
        // key generator's jrtools-private-key.txt).
        const string PublicX = "9pIs+NonoIjF5KkxTjy7r4rCIEKhlqoKrxVl8mRIvHE=";
        const string PublicY = "DALkWu78Bp+H6FG0rwT9AxBwZaKGfQSQEzr6MzJu8Sg=";
        static readonly byte[] Seal = Convert.FromBase64String(
            "ppIRN9zq6FJtjlRBveqM+dxhaatHERt97NpptDCQNDY=");
        const string RegPath = @"Software\JR Tools\Licence";

        static readonly ECParameters PublicKey =
            LicenceKey.PublicKey(PublicX, PublicY);

        public static string Contact = "your JR Tools administrator";

        // ---- machine id ------------------------------------------------------
        static uint? _machine;
        public static uint MachineId
        {
            get
            {
                if (_machine.HasValue)
                    return _machine.Value;
                string source = Environment.MachineName;
                try
                {
                    using (var hklm = RegistryKey.OpenBaseKey(
                        RegistryHive.LocalMachine, RegistryView.Registry64))
                    using (var key = hklm.OpenSubKey(
                        @"SOFTWARE\Microsoft\Cryptography"))
                    {
                        var guid = key == null ? null
                            : key.GetValue("MachineGuid") as string;
                        if (!string.IsNullOrEmpty(guid))
                            source = guid;
                    }
                }
                catch (Exception)
                {
                }
                byte[] hash;
                using (var sha = SHA256.Create())
                    hash = sha.ComputeHash(Encoding.UTF8.GetBytes(
                        "JRTools|" + source.ToLowerInvariant()));
                uint id = ((uint)hash[0] << 24) | ((uint)hash[1] << 16)
                          | ((uint)hash[2] << 8) | hash[3];
                if (id == 0)
                    id = 1;             // 0 means "any PC" in a key
                _machine = id;
                return id;
            }
        }

        public static string MachineText
        {
            get
            {
                string hex = MachineId.ToString("X8");
                return hex.Substring(0, 4) + "-" + hex.Substring(4);
            }
        }

        // ---- status ------------------------------------------------------------
        public static LicenceStatus Check()
        {
            Record record = Load();
            if (record == null || string.IsNullOrEmpty(record.Key))
                return new LicenceStatus
                {
                    Valid = false,
                    Message = "No product key entered yet."
                };
            return Evaluate(record, false);
        }

        /// <summary>Enter a product key on this PC.</summary>
        public static LicenceStatus Activate(string keyText)
        {
            string reason;
            LicenceKey key = LicenceKey.Parse(keyText, PublicKey, out reason);
            if (key == null)
                return new LicenceStatus { Valid = false, Message = reason };
            string clean = LicenceKey.Format(LicenceKey.Clean(keyText));
            int today = Today;
            int first = FirstUse(key.Serial);
            var record = new Record
            {
                Key = clean,
                Activated = first > 0 ? first : today,
                LastSeen = Math.Max(today, (Load() ?? new Record()).LastSeen)
            };
            LicenceStatus status = Evaluate(record, true);
            if (status.Valid)
            {
                if (first <= 0)
                    SetFirstUse(key.Serial, record.Activated);
                Save(record);
            }
            return status;
        }

        public static void Remove()
        {
            try
            {
                Registry.CurrentUser.DeleteSubKeyTree(RegPath, false);
            }
            catch (Exception)
            {
            }
            // the first-use day of each key is kept on purpose
            try
            {
                if (File.Exists(DataFile))
                    File.Delete(DataFile);
            }
            catch (Exception)
            {
            }
        }

        static LicenceStatus Evaluate(Record record, bool activating)
        {
            var status = new LicenceStatus { KeyText = record.Key };
            string reason;
            LicenceKey key = LicenceKey.Parse(record.Key, PublicKey,
                                              out reason);
            if (key == null)
            {
                status.Message = reason;
                return status;
            }
            status.Key = key;
            int today = Today;
            if (key.Machine != 0 && key.Machine != MachineId)
            {
                status.Message = "This product key is for another PC (this "
                    + "PC's Machine ID is " + MachineText + ").";
                return status;
            }
            if (today < record.LastSeen - 1)
            {
                status.Message = "The PC date is earlier than the last time "
                    + "JR Tools was used. Correct the date and time.";
                return status;
            }
            DateTime activated = LicenceKey.Epoch.AddDays(record.Activated);
            switch (key.Type)
            {
                case KeyType.TrialDays:
                    if (activating && record.Activated == today
                        && DateTime.Today > key.Limit)
                    {
                        status.Message = string.Format("This key had to be "
                            + "activated before {0:dd MMM yyyy}. Ask {1} for "
                            + "a new key.", key.Limit, Contact);
                        return status;
                    }
                    status.Expires = activated.AddDays(key.Days - 1);
                    break;
                case KeyType.UntilDate:
                    status.Expires = key.Limit;
                    break;
                default:
                    status.Expires = null;
                    break;
            }
            if (status.Expires.HasValue && DateTime.Today > status.Expires.Value)
            {
                status.Message = string.Format("Your JR Tools licence ended on "
                    + "{0:dd MMM yyyy}. Ask {1} for a new product key.",
                    status.Expires.Value, Contact);
                return status;
            }
            status.Valid = true;
            status.Message = !status.Expires.HasValue
                ? "Licensed - permanent."
                : string.Format("Licensed until {0:dd MMM yyyy} ({1} day{2} "
                    + "left).", status.Expires.Value, status.DaysLeft,
                    status.DaysLeft == 1 ? "" : "s");
            if (!activating && today > record.LastSeen)
            {
                record.LastSeen = today;
                Save(record);
            }
            return status;
        }

        // ---- storage -------------------------------------------------------------
        sealed class Record
        {
            public string Key = "";
            public int Activated;       // days since LicenceKey.Epoch
            public int LastSeen;
        }

        static int Today
        {
            get { return (int)(DateTime.Today - LicenceKey.Epoch).TotalDays; }
        }

        static string DataFile
        {
            get
            {
                return Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.LocalApplicationData),
                    "JR Tools", "licence.dat");
            }
        }

        static string Tag(string text)
        {
            using (var hmac = new HMACSHA256(Seal))
                return Convert.ToBase64String(hmac.ComputeHash(
                    Encoding.UTF8.GetBytes(MachineText + "|" + text)));
        }

        static string Pack(Record r)
        {
            string body = string.Format("{0}|{1}|{2}", r.Key, r.Activated,
                                        r.LastSeen);
            return body + "|" + Tag(body);
        }

        static Record Unpack(string text)
        {
            if (string.IsNullOrEmpty(text))
                return null;
            int cut = text.LastIndexOf('|');
            if (cut < 0 || Tag(text.Substring(0, cut)) != text.Substring(cut + 1))
                return null;            // edited or from another PC
            string[] parts = text.Substring(0, cut).Split('|');
            if (parts.Length != 3)
                return null;
            int activated, last;
            if (!int.TryParse(parts[1], out activated)
                || !int.TryParse(parts[2], out last))
                return null;
            return new Record { Key = parts[0], Activated = activated,
                                LastSeen = last };
        }

        static Record Load()
        {
            Record fromReg = null, fromFile = null;
            try
            {
                using (var key = Registry.CurrentUser.OpenSubKey(RegPath))
                    if (key != null)
                        fromReg = Unpack(key.GetValue("Data") as string);
            }
            catch (Exception)
            {
            }
            try
            {
                if (File.Exists(DataFile))
                    fromFile = Unpack(File.ReadAllText(DataFile).Trim());
            }
            catch (Exception)
            {
            }
            if (fromReg == null)
                return fromFile;
            if (fromFile == null || fromFile.Key != fromReg.Key)
                return fromReg;
            return new Record
            {
                Key = fromReg.Key,
                Activated = Math.Min(fromReg.Activated, fromFile.Activated),
                LastSeen = Math.Max(fromReg.LastSeen, fromFile.LastSeen)
            };
        }

        static void Save(Record record)
        {
            string text = Pack(record);
            try
            {
                using (var key = Registry.CurrentUser.CreateSubKey(RegPath))
                    key.SetValue("Data", text);
            }
            catch (Exception)
            {
            }
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(DataFile));
                File.WriteAllText(DataFile, text);
            }
            catch (Exception)
            {
            }
        }

        // first activation day of each key serial on this PC
        const string HistoryPath = @"Software\JR Tools\History";

        static int FirstUse(int serial)
        {
            try
            {
                using (var key = Registry.CurrentUser.OpenSubKey(HistoryPath))
                {
                    var text = key == null ? null
                        : key.GetValue(serial.ToString("X6")) as string;
                    if (string.IsNullOrEmpty(text))
                        return 0;
                    int cut = text.IndexOf('|');
                    string day = cut < 0 ? text : text.Substring(0, cut);
                    if (cut < 0 || Tag(serial + ":" + day) != text.Substring(cut + 1))
                        return 0;
                    return int.Parse(day);
                }
            }
            catch (Exception)
            {
                return 0;
            }
        }

        static void SetFirstUse(int serial, int day)
        {
            try
            {
                using (var key = Registry.CurrentUser.CreateSubKey(HistoryPath))
                    key.SetValue(serial.ToString("X6"),
                                 day + "|" + Tag(serial + ":" + day));
            }
            catch (Exception)
            {
            }
        }
    }
}
