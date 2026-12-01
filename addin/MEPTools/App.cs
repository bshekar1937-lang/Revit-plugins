using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Media.Imaging;
using Autodesk.Revit.UI;

namespace MEPTools
{
    /// <summary>Creates the "MEP Tools" ribbon tab when Revit starts.</summary>
    public class App : IExternalApplication
    {
        const string TabName = "MEP Tools";

        public Result OnStartup(UIControlledApplication application)
        {
            try
            {
                try { application.CreateRibbonTab(TabName); } catch (Autodesk.Revit.Exceptions.ArgumentException) { }
                RibbonPanel panel = application.GetRibbonPanels(TabName).FirstOrDefault(p => p.Name == "Electrical")
                                    ?? application.CreateRibbonPanel(TabName, "Electrical");
                string dll = Assembly.GetExecutingAssembly().Location;

                Add(panel, dll, "DuplicatePanelNames", "Duplicate\nPanel Names", "MEPTools.Tools.DuplicatePanelNamesCommand",
                    "Find panels that share the same Panel Name.",
                    "Filter by scope, category, level and family; ignore case, spaces or separators. " +
                    "Duplicates are listed in a table and shown isolated and coloured in a 3D view.");
                Add(panel, dll, "UncircuitedFixtures", "Uncircuited\nFixtures", "MEPTools.Tools.UncircuitedFixturesCommand",
                    "Find fixtures and devices that are not on a circuit.",
                    "Checks Power, Data, Fire Alarm, Security and other connector types. Red = not circuited, " +
                    "orange = partially circuited.");
                Add(panel, dll, "PanelNameFromRoom", "Panel Name\nfrom Room", "MEPTools.Tools.PanelNameFromRoomCommand",
                    "Name DB panels after the room they are in, e.g. room 304 -> DB-A2-L03-04.",
                    "Rooms from this model or a link; filter by room name, number and Short Name. Every change is " +
                    "previewed (existing vs new) before Panel Name is written. One Ctrl+Z undoes it.");
                PushButton dims = Add(panel, dll, "PanelDimensions", "Panel\nDimensions", "MEPTools.Tools.PanelDimensionsCommand",
                    "Length x width x height of every panel with its Panel Name.",
                    "Measures in the panel's own axes. Batch mode reads many .rvt files in the background " +
                    "(detached, closed without saving) into one table and CSV. Works with no model open.");
                dims.AvailabilityClassName = "MEPTools.Tools.AlwaysAvailable";

                RibbonPanel about = application.GetRibbonPanels(TabName).FirstOrDefault(p => p.Name == "About")
                                    ?? application.CreateRibbonPanel(TabName, "About");
                PushButton licence = Add(about, dll, "License", "Licence", "MEPTools.Common.LicenseCommand",
                    "Licence status, request code and activation.",
                    "MEP Tools can be used free for 30 days. After that each user needs an activation key from the " +
                    "administrator: send the request code shown here and paste the key you receive.");
                licence.AvailabilityClassName = "MEPTools.Tools.AlwaysAvailable";
                return Result.Succeeded;
            }
            catch (Exception ex)
            {
                TaskDialog.Show("MEP Tools", "The MEP Tools ribbon could not be created:\n" + ex.Message);
                return Result.Failed;
            }
        }

        public Result OnShutdown(UIControlledApplication application) { return Result.Succeeded; }

        static PushButton Add(RibbonPanel panel, string dll, string key, string text, string command,
                              string tooltip, string description)
        {
            var data = new PushButtonData("MEPTools_" + key, text, dll, command)
            {
                ToolTip = tooltip,
                LongDescription = description,
                LargeImage = Icon(key + "32.png"),
                Image = Icon(key + "16.png"),
            };
            return (PushButton)panel.AddItem(data);
        }

        static BitmapSource Icon(string file)
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            string name = asm.GetManifestResourceNames().FirstOrDefault(n => n.EndsWith("." + file));
            if (name == null) return null;
            using (Stream s = asm.GetManifestResourceStream(name))
            {
                var img = new BitmapImage();
                img.BeginInit();
                img.StreamSource = s;
                img.CacheOption = BitmapCacheOption.OnLoad;
                img.EndInit();
                img.Freeze();
                return img;
            }
        }
    }
}
