// JR Tools key generator - for the tool owner only, never give this out.
// Needs "jrtools-private-key.txt" in the same folder (or its path as
// --private-key). Run it, answer the questions, and the product key is
// printed and copied to the clipboard. Every key is added to
// issued-keys.csv next to the private key.
//
//   JRTools-KeyGen.exe                       interactive
//   JRTools-KeyGen.exe trial 30              30 days from activation
//   JRTools-KeyGen.exe until 2027-12-31      valid until a date
//   JRTools-KeyGen.exe permanent             never expires
//     options: --machine 1A2B-3C4D  (lock to one PC; its Machine ID is in
//              JR Tools > Licence)   --customer "Name"   --activate-by DAYS
//   JRTools-KeyGen.exe new-keypair           make a NEW key pair (old keys
//                                            stop working in new builds)
using System;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using JRTools.Licensing;

namespace JRTools.KeyGen
{
    static class Program
    {
        static int Main(string[] args)
        {
            try
            {
                return Run(args);
            }
            catch (Exception error)
            {
                Console.WriteLine();
                Console.WriteLine("ERROR: " + error.Message);
                Pause(args);
                return 1;
            }
        }

        static int Run(string[] args)
        {
            Console.WriteLine("JR Tools - product key generator");
            Console.WriteLine("================================");
            string keyFile = Option(args, "--private-key") ?? Path.Combine(
                AppDomain.CurrentDomain.BaseDirectory, "jrtools-private-key.txt");

            if (args.Length > 0 && args[0] == "new-keypair")
                return NewKeyPair(keyFile);

            if (!File.Exists(keyFile))
                throw new Exception("Private key not found: " + keyFile
                    + "\nPut jrtools-private-key.txt next to this program.");
            ECParameters privateKey = ReadPrivateKey(keyFile);

            var key = new LicenceKey
            {
                Issued = DateTime.Today,
                Serial = RandomSerial()
            };
            string customer = Option(args, "--customer");
            string kind = args.Length > 0 && !args[0].StartsWith("--")
                ? args[0].ToLowerInvariant() : null;
            bool interactive = kind == null;

            if (interactive)
            {
                Console.WriteLine();
                Console.WriteLine("  1  Trial - N days from activation (e.g. 30)");
                Console.WriteLine("  2  Valid until a date");
                Console.WriteLine("  3  Permanent");
                kind = Ask("Choose 1, 2 or 3", "1");
                kind = kind == "2" ? "until" : kind == "3" ? "permanent" : "trial";
            }

            int activateBy = 60;
            int.TryParse(Option(args, "--activate-by") ?? "60", out activateBy);
            if (kind == "trial" || kind == "days")
            {
                key.Type = KeyType.TrialDays;
                string days = interactive ? Ask("Days", "30")
                    : (args.Length > 1 ? args[1] : "30");
                key.Days = int.Parse(days, CultureInfo.InvariantCulture);
                if (interactive)
                    int.TryParse(Ask("Must be activated within how many days",
                                     "60"), out activateBy);
                key.Limit = DateTime.Today.AddDays(activateBy);
            }
            else if (kind == "until")
            {
                key.Type = KeyType.UntilDate;
                string date = interactive
                    ? Ask("Valid until (yyyy-mm-dd)",
                          DateTime.Today.AddYears(1).ToString("yyyy-MM-dd"))
                    : args[1];
                key.Limit = DateTime.ParseExact(date, "yyyy-MM-dd",
                    CultureInfo.InvariantCulture);
            }
            else if (kind == "permanent")
            {
                key.Type = KeyType.Perpetual;
                key.Limit = LicenceKey.Epoch;
            }
            else
            {
                throw new Exception("Unknown key type '" + kind
                    + "' - use trial, until or permanent.");
            }

            string machine = Option(args, "--machine");
            if (interactive)
                machine = Ask("Lock to one PC? Machine ID from JR Tools > "
                              + "Licence (Enter = any PC)", "");
            if (!string.IsNullOrWhiteSpace(machine))
                key.Machine = uint.Parse(machine.Replace("-", "").Trim(),
                                         NumberStyles.HexNumber);
            if (interactive)
                customer = Ask("Customer / team name (for your records)",
                               customer ?? "");

            string text = key.Sign(privateKey);
            Console.WriteLine();
            Console.WriteLine(key.Describe()
                + (key.Machine != 0 ? ", this PC only: " + MachineText(key.Machine)
                                    : ", any PC")
                + ", serial " + key.SerialText);
            Console.WriteLine();
            Console.WriteLine(text);
            Console.WriteLine();
            Log(keyFile, key, customer, text);
            if (CopyToClipboard(text))
                Console.WriteLine("(copied to the clipboard)");
            Pause(args);
            return 0;
        }

        static string MachineText(uint machine)
        {
            string hex = machine.ToString("X8");
            return hex.Substring(0, 4) + "-" + hex.Substring(4);
        }

        static int NewKeyPair(string keyFile)
        {
            if (File.Exists(keyFile))
                throw new Exception(keyFile + " already exists - move it away "
                    + "first. Keys made with it stop working once the add-in "
                    + "is built with a new public key.");
            ECParameters p;
            using (var ecdsa = ECDsa.Create(ECCurve.NamedCurves.nistP256))
                p = ecdsa.ExportParameters(true);
            File.WriteAllText(keyFile,
                "# JR Tools PRIVATE signing key - keep it secret, keep a backup.\n"
                + "X=" + Convert.ToBase64String(p.Q.X) + "\n"
                + "Y=" + Convert.ToBase64String(p.Q.Y) + "\n"
                + "D=" + Convert.ToBase64String(p.D) + "\n");
            Console.WriteLine("Written " + keyFile);
            Console.WriteLine("Public key for Licence.cs:");
            Console.WriteLine("  X = " + Convert.ToBase64String(p.Q.X));
            Console.WriteLine("  Y = " + Convert.ToBase64String(p.Q.Y));
            return 0;
        }

        static ECParameters ReadPrivateKey(string path)
        {
            string x = null, y = null, d = null;
            foreach (string raw in File.ReadAllLines(path))
            {
                string line = raw.Trim();
                if (line.StartsWith("X=")) x = line.Substring(2);
                else if (line.StartsWith("Y=")) y = line.Substring(2);
                else if (line.StartsWith("D=")) d = line.Substring(2);
            }
            if (x == null || y == null || d == null)
                throw new Exception("The private key file is damaged: " + path);
            return new ECParameters
            {
                Curve = ECCurve.NamedCurves.nistP256,
                Q = new ECPoint
                {
                    X = Convert.FromBase64String(x),
                    Y = Convert.FromBase64String(y)
                },
                D = Convert.FromBase64String(d)
            };
        }

        static void Log(string keyFile, LicenceKey key, string customer,
                        string text)
        {
            try
            {
                string log = Path.Combine(Path.GetDirectoryName(
                    Path.GetFullPath(keyFile)), "issued-keys.csv");
                if (!File.Exists(log))
                    File.WriteAllText(log, "Issued,Serial,Type,Details,Machine,"
                                           + "Customer,Key\n");
                File.AppendAllText(log, string.Format(
                    "{0:yyyy-MM-dd},{1},{2},\"{3}\",{4},\"{5}\",{6}\n",
                    key.Issued, key.SerialText, key.Type, key.Describe(),
                    key.Machine == 0 ? "any" : MachineText(key.Machine),
                    (customer ?? "").Replace("\"", "'"), text));
                Console.WriteLine("Saved to " + log);
            }
            catch (Exception error)
            {
                Console.WriteLine("(could not write issued-keys.csv: "
                                  + error.Message + ")");
            }
        }

        static bool CopyToClipboard(string text)
        {
            if (Environment.OSVersion.Platform != PlatformID.Win32NT)
                return false;
            try
            {
                var info = new System.Diagnostics.ProcessStartInfo("clip.exe")
                {
                    RedirectStandardInput = true,
                    UseShellExecute = false,
                    CreateNoWindow = true
                };
                using (var clip = System.Diagnostics.Process.Start(info))
                {
                    clip.StandardInput.Write(text);
                    clip.StandardInput.Close();
                    clip.WaitForExit(3000);
                }
                return true;
            }
            catch (Exception)
            {
                return false;
            }
        }

        static int RandomSerial()
        {
            var bytes = new byte[3];
            using (var rng = RandomNumberGenerator.Create())
                rng.GetBytes(bytes);
            return (bytes[0] << 16) | (bytes[1] << 8) | bytes[2];
        }

        static string Option(string[] args, string name)
        {
            for (int i = 0; i < args.Length - 1; i++)
                if (args[i] == name)
                    return args[i + 1];
            return null;
        }

        static string Ask(string question, string fallback)
        {
            Console.Write(question + (fallback != "" ? " [" + fallback + "]" : "")
                          + ": ");
            string answer = Console.ReadLine();
            return string.IsNullOrWhiteSpace(answer) ? fallback : answer.Trim();
        }

        static void Pause(string[] args)
        {
            if (args.Length == 0 && !Console.IsInputRedirected)
            {
                Console.WriteLine("Press Enter to close.");
                Console.ReadLine();
            }
        }
    }
}
