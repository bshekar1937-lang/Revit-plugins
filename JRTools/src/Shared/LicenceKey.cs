// Product key format shared by the add-in (verifies) and the key generator
// (signs). A key is 16 bytes of data + a 64-byte ECDSA P-256 signature,
// written in Base32 as "JRT-XXXXXXXX-XXXXXXXX-...". Only the holder of the
// private key (key generator) can make keys; the add-in only has the
// public key, so reading the DLL does not let anyone create keys.
using System;
using System.Security.Cryptography;
using System.Text;

namespace JRTools.Licensing
{
    public enum KeyType : byte
    {
        TrialDays = 1,      // valid N days from activation on each PC
        UntilDate = 2,      // valid until a fixed date
        Perpetual = 3       // never expires
    }

    public sealed class LicenceKey
    {
        public static readonly DateTime Epoch = new DateTime(2025, 1, 1);
        const byte Magic = 0x4A;        // 'J'
        const byte FormatVersion = 1;
        const int DataLength = 16;
        const int SignatureLength = 64;
        const string Alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        public const string Prefix = "JRT";

        public KeyType Type;
        public int Days;                // TrialDays: length of the trial
        public DateTime Issued;
        public DateTime Limit;          // TrialDays: activate before; UntilDate: end
        public uint Machine;            // 0 = any PC
        public int Serial;              // 24-bit number, for your records

        public string SerialText { get { return Serial.ToString("X6"); } }

        public byte[] Data()
        {
            var d = new byte[DataLength];
            d[0] = Magic;
            d[1] = FormatVersion;
            d[2] = (byte)Type;
            WriteU16(d, 3, Days);
            WriteU16(d, 5, (int)(Issued.Date - Epoch).TotalDays);
            WriteU16(d, 7, Type == KeyType.Perpetual ? 0
                : (int)(Limit.Date - Epoch).TotalDays);
            d[9] = (byte)(Machine >> 24);
            d[10] = (byte)(Machine >> 16);
            d[11] = (byte)(Machine >> 8);
            d[12] = (byte)Machine;
            d[13] = (byte)(Serial >> 16);
            d[14] = (byte)(Serial >> 8);
            d[15] = (byte)Serial;
            return d;
        }

        static void WriteU16(byte[] d, int at, int value)
        {
            if (value < 0 || value > 65535)
                throw new ArgumentOutOfRangeException("value");
            d[at] = (byte)(value >> 8);
            d[at + 1] = (byte)value;
        }

        static int ReadU16(byte[] d, int at)
        {
            return (d[at] << 8) | d[at + 1];
        }

        // ---- signing (key generator only) ------------------------------
        public string Sign(ECParameters privateKey)
        {
            byte[] data = Data();
            byte[] signature;
            using (var ecdsa = ECDsa.Create(privateKey))
                signature = ecdsa.SignData(data, HashAlgorithmName.SHA256);
            if (signature.Length != SignatureLength)
                throw new CryptographicException("unexpected signature size");
            var all = new byte[DataLength + SignatureLength];
            Buffer.BlockCopy(data, 0, all, 0, DataLength);
            Buffer.BlockCopy(signature, 0, all, DataLength, SignatureLength);
            return Format(Encode(all));
        }

        // ---- reading (add-in) ----------------------------------------------
        /// <summary>Parse and verify a key; null with a reason when it is
        /// not a genuine key.</summary>
        public static LicenceKey Parse(string text, ECParameters publicKey,
                                       out string reason)
        {
            reason = null;
            byte[] all = Decode(Clean(text));
            if (all == null || all.Length != DataLength + SignatureLength)
            {
                reason = "This is not a JR Tools product key (wrong length "
                         + "or characters). Copy the whole key.";
                return null;
            }
            var data = new byte[DataLength];
            var signature = new byte[SignatureLength];
            Buffer.BlockCopy(all, 0, data, 0, DataLength);
            Buffer.BlockCopy(all, DataLength, signature, 0, SignatureLength);
            bool genuine;
            try
            {
                using (var ecdsa = ECDsa.Create(publicKey))
                    genuine = ecdsa.VerifyData(data, signature,
                                               HashAlgorithmName.SHA256);
            }
            catch (Exception)
            {
                genuine = false;
            }
            if (!genuine || data[0] != Magic || data[1] != FormatVersion)
            {
                reason = "This product key is not valid.";
                return null;
            }
            var key = new LicenceKey
            {
                Type = (KeyType)data[2],
                Days = ReadU16(data, 3),
                Issued = Epoch.AddDays(ReadU16(data, 5)),
                Limit = Epoch.AddDays(ReadU16(data, 7)),
                Machine = ((uint)data[9] << 24) | ((uint)data[10] << 16)
                          | ((uint)data[11] << 8) | data[12],
                Serial = (data[13] << 16) | (data[14] << 8) | data[15]
            };
            if (key.Type != KeyType.TrialDays && key.Type != KeyType.UntilDate
                && key.Type != KeyType.Perpetual)
            {
                reason = "This product key is for a newer JR Tools version.";
                return null;
            }
            return key;
        }

        /// <summary>The key in its standard written form.</summary>
        public static string Clean(string text)
        {
            var sb = new StringBuilder();
            string upper = (text ?? "").ToUpperInvariant().Trim();
            if (upper.StartsWith(Prefix))
                upper = upper.Substring(Prefix.Length);
            foreach (char c in upper)
                if (Alphabet.IndexOf(c) >= 0)
                    sb.Append(c);
            return sb.ToString();
        }

        public static string Format(string body)
        {
            var sb = new StringBuilder(Prefix);
            for (int i = 0; i < body.Length; i += 8)
                sb.Append('-').Append(body.Substring(i,
                    Math.Min(8, body.Length - i)));
            return sb.ToString();
        }

        static string Encode(byte[] bytes)
        {
            var sb = new StringBuilder();
            int buffer = 0, bits = 0;
            foreach (byte b in bytes)
            {
                buffer = (buffer << 8) | b;
                bits += 8;
                while (bits >= 5)
                {
                    sb.Append(Alphabet[(buffer >> (bits - 5)) & 31]);
                    bits -= 5;
                }
            }
            if (bits > 0)
                sb.Append(Alphabet[(buffer << (5 - bits)) & 31]);
            return sb.ToString();
        }

        static byte[] Decode(string text)
        {
            if (string.IsNullOrEmpty(text))
                return null;
            var bytes = new System.Collections.Generic.List<byte>();
            int buffer = 0, bits = 0;
            foreach (char c in text)
            {
                int v = Alphabet.IndexOf(c);
                if (v < 0)
                    return null;
                buffer = (buffer << 5) | v;
                bits += 5;
                if (bits >= 8)
                {
                    bytes.Add((byte)(buffer >> (bits - 8)));
                    bits -= 8;
                }
                buffer &= (1 << bits) - 1;
            }
            return bytes.ToArray();
        }

        // ---- keys ------------------------------------------------------------
        public static ECParameters PublicKey(string xBase64, string yBase64)
        {
            return new ECParameters
            {
                Curve = ECCurve.NamedCurves.nistP256,
                Q = new ECPoint
                {
                    X = Convert.FromBase64String(xBase64),
                    Y = Convert.FromBase64String(yBase64)
                }
            };
        }

        public string Describe()
        {
            switch (Type)
            {
                case KeyType.TrialDays:
                    return string.Format("{0}-day licence (activate before "
                        + "{1:dd MMM yyyy})", Days, Limit);
                case KeyType.UntilDate:
                    return string.Format("Licence until {0:dd MMM yyyy}",
                                         Limit);
                default:
                    return "Permanent licence";
            }
        }
    }
}
