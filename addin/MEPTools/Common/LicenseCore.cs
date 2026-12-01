using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace MEPTools.Common
{
    public enum LicenseKind { Licensed, Trial, Expired }

    public class LicenseStatus
    {
        public LicenseKind Kind;
        public int DaysLeft;                 // trial days or licence days left (-1 = permanent licence)
        public string Licensee = "";
        public DateTime? Expiry;             // licence expiry (null = permanent)
        public string Message = "";
        public bool Allowed { get { return Kind != LicenseKind.Expired; } }
    }

    /// <summary>
    /// 30-day trial, then an activation key issued by the admin.
    ///
    /// A key is "payload.signature": the payload names the request code of the
    /// PC it is for ("*" = any PC), the expiry date ("PERM" = no expiry) and the
    /// licensee; the signature is ECDSA P-256 / SHA-256 made with the admin's
    /// PRIVATE key. Only the PUBLIC key is inside the add-in, so keys cannot be
    /// made without the admin's private key file.
    ///
    /// No Revit or WPF code here, so the logic can be tested on its own.
    /// </summary>
    public static class LicenseCore
    {
        public const int TrialDays = 30;
        public const string PrivateKeyFileName = "MEPTools.private.key";

        // Public half of the admin key pair (P-256, base64url X and Y).
        const string PublicX = "_Wga-FLoe8bw5h6-E8GaImPkYHHLluf6obRvwL5YPH4";
        const string PublicY = "7hdfYYnpc9vJZXiVZbx6sPOUNJ_Nn-a1QRhYaa0ETZs";

        // ---- request code (identifies one Windows user on one PC) -------------
        public static string RequestCode()
        {
            string machineGuid = "";
            try
            {
                using (var key = Microsoft.Win32.RegistryKey.OpenBaseKey(Microsoft.Win32.RegistryHive.LocalMachine,
                                                                         Microsoft.Win32.RegistryView.Registry64)
                                     .OpenSubKey(@"SOFTWARE\Microsoft\Cryptography"))
                    machineGuid = key == null ? "" : Convert.ToString(key.GetValue("MachineGuid"));
            }
            catch { }
            return RequestCodeFor(Environment.MachineName, Environment.UserName, machineGuid);
        }

        public static string RequestCodeFor(string machine, string user, string machineGuid)
        {
            byte[] hash;
            using (var sha = SHA256.Create())
                hash = sha.ComputeHash(Encoding.UTF8.GetBytes(
                    "MEPTools|" + (machine ?? "").ToUpperInvariant() + "|" + (user ?? "").ToUpperInvariant() + "|" + (machineGuid ?? "").ToUpperInvariant()));
            string b32 = Base32(hash.Take(10).ToArray());      // 16 characters
            return string.Join("-", Enumerable.Range(0, 4).Select(i => b32.Substring(i * 4, 4)));
        }

        public static string NormaliseCode(string code)
        {
            return new string((code ?? "").ToUpperInvariant().Where(char.IsLetterOrDigit).ToArray());
        }

        // ---- keys ----------------------------------------------------------------
        public static string MakeKey(string requestCode, DateTime? expiry, string licensee, string privateKeyText)
        {
            string code = requestCode.Trim() == "*" ? "*" : NormaliseCode(requestCode);
            if (code != "*" && code.Length != 16) throw new ArgumentException("The request code must have 16 letters / digits (or * for any PC).");
            string payload = "v1|" + code + "|" + (expiry.HasValue ? expiry.Value.ToString("yyyyMMdd") : "PERM") + "|" +
                             (licensee ?? "").Replace("|", "/").Trim();
            byte[] data = Encoding.UTF8.GetBytes(payload);
            using (ECDsa ec = ECDsa.Create(PrivateParameters(privateKeyText)))
                return B64u(data) + "." + B64u(ec.SignData(data, HashAlgorithmName.SHA256));
        }

        public static bool Verify(string key, string requestCode, DateTime today,
                                  out string licensee, out DateTime? expiry, out string error)
        {
            licensee = ""; expiry = null; error = "";
            try
            {
                string[] parts = (key ?? "").Trim().Replace(" ", "").Replace("\r", "").Replace("\n", "").Split('.');
                if (parts.Length != 2) { error = "This is not a valid activation key."; return false; }
                byte[] data = FromB64u(parts[0]), sig = FromB64u(parts[1]);
                using (ECDsa ec = ECDsa.Create(PublicParameters()))
                    if (!ec.VerifyData(data, sig, HashAlgorithmName.SHA256)) { error = "This activation key is not genuine."; return false; }
                string[] f = Encoding.UTF8.GetString(data).Split('|');
                if (f.Length != 4 || f[0] != "v1") { error = "This activation key is not valid for this version."; return false; }
                if (f[1] != "*" && f[1] != NormaliseCode(requestCode)) { error = "This activation key was made for a different PC or Windows user."; return false; }
                licensee = f[3];
                if (f[2] != "PERM")
                {
                    expiry = DateTime.ParseExact(f[2], "yyyyMMdd", System.Globalization.CultureInfo.InvariantCulture);
                    if (today.Date > expiry.Value.Date) { error = "This activation key expired on " + expiry.Value.ToString("d MMM yyyy") + "."; return false; }
                }
                return true;
            }
            catch (Exception ex) { error = "This activation key could not be read (" + ex.Message + ")."; return false; }
        }

        /// <summary>Decide what the user may do.</summary>
        public static LicenseStatus Evaluate(DateTime now, DateTime trialStart, DateTime lastSeen, string key, string requestCode)
        {
            string licensee, error; DateTime? expiry;
            if (!string.IsNullOrEmpty(key) && Verify(key, requestCode, now, out licensee, out expiry, out error))
                return new LicenseStatus
                {
                    Kind = LicenseKind.Licensed, Licensee = licensee, Expiry = expiry,
                    DaysLeft = expiry.HasValue ? (int)(expiry.Value.Date - now.Date).TotalDays + 1 : -1,
                    Message = "Licensed" + (licensee.Length > 0 ? " to " + licensee : "") +
                              (expiry.HasValue ? " until " + expiry.Value.ToString("d MMM yyyy") : " (no expiry)") + "."
                };
            if (now.Date < lastSeen.Date.AddDays(-1))
                return new LicenseStatus { Kind = LicenseKind.Expired, Message = "The PC date is earlier than the last time MEP Tools was used. Correct the date or activate MEP Tools." };
            int used = (int)(now.Date - trialStart.Date).TotalDays;
            int left = TrialDays - used;
            if (left > 0)
                return new LicenseStatus { Kind = LicenseKind.Trial, DaysLeft = left, Message = "Trial: " + left + " day" + (left == 1 ? "" : "s") + " left of " + TrialDays + "." };
            return new LicenseStatus
            {
                Kind = LicenseKind.Expired,
                Message = "The " + TrialDays + "-day trial has ended" + (string.IsNullOrEmpty(key) ? "." : " and the saved key is no longer valid.") +
                          " Send your request code to your administrator to get an activation key."
            };
        }

        // ---- key material ----------------------------------------------------------
        static ECParameters PublicParameters()
        {
            return new ECParameters { Curve = ECCurve.NamedCurves.nistP256, Q = new ECPoint { X = FromB64u(PublicX), Y = FromB64u(PublicY) } };
        }

        /// <summary>Private key file: three lines "x=", "y=", "d=" (base64url).</summary>
        static ECParameters PrivateParameters(string text)
        {
            var values = text.Split('\n').Select(l => l.Trim()).Where(l => l.Contains("="))
                             .ToDictionary(l => l.Substring(0, l.IndexOf('=')), l => l.Substring(l.IndexOf('=') + 1));
            if (!values.ContainsKey("x") || !values.ContainsKey("y") || !values.ContainsKey("d"))
                throw new InvalidDataException("The private key file is not valid.");
            if (values["x"] != PublicX || values["y"] != PublicY)
                throw new InvalidDataException("This private key does not belong to this version of MEP Tools.");
            return new ECParameters
            {
                Curve = ECCurve.NamedCurves.nistP256, D = FromB64u(values["d"]),
                Q = new ECPoint { X = FromB64u(values["x"]), Y = FromB64u(values["y"]) }
            };
        }

        public static string PrivateKeyPath()
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "MEPTools", PrivateKeyFileName);
        }

        // ---- encodings ---------------------------------------------------------------
        public static string B64u(byte[] data)
        {
            return Convert.ToBase64String(data).TrimEnd('=').Replace('+', '-').Replace('/', '_');
        }

        public static byte[] FromB64u(string text)
        {
            string s = text.Replace('-', '+').Replace('_', '/');
            return Convert.FromBase64String(s + new string('=', (4 - s.Length % 4) % 4));
        }

        static string Base32(byte[] data)
        {
            const string alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";   // no I, O, 0, 1
            var sb = new StringBuilder();
            int buffer = 0, bits = 0;
            foreach (byte b in data)
            {
                buffer = (buffer << 8) | b; bits += 8;
                while (bits >= 5) { sb.Append(alphabet[(buffer >> (bits - 5)) & 31]); bits -= 5; }
            }
            if (bits > 0) sb.Append(alphabet[(buffer << (5 - bits)) & 31]);
            return sb.ToString();
        }
    }
}
