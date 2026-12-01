using System;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Electrical;

namespace MEPTools.Common
{
    /// <summary>Revit API helpers shared by every tool (Revit 2023 - 2027).</summary>
    public static class Rv
    {
        // ----- ids -------------------------------------------------------------
        /// <summary>ElementId -> number. IntegerValue was removed in Revit 2026,
        /// Value exists from 2024.</summary>
        public static long IdValue(ElementId id)
        {
#if R2024_OR_GREATER
            return id.Value;
#else
            return id.IntegerValue;
#endif
        }

        public static ElementId NewId(long value)
        {
#if R2024_OR_GREATER
            return new ElementId(value);
#else
            return new ElementId((int)value);
#endif
        }

        public static bool IsValid(ElementId id)
        {
            return id != null && id != ElementId.InvalidElementId;
        }

        // ----- units -----------------------------------------------------------
        public static double MmToFeet(double mm)
        {
            return UnitUtils.ConvertToInternalUnits(mm, UnitTypeId.Millimeters);
        }

        // ----- enums by name (some names do not exist in every version) --------
        public static BuiltInCategory? Category(string name)
        {
            BuiltInCategory value;
            return Enum.TryParse(name, out value) ? value : (BuiltInCategory?)null;
        }

        public static BuiltInParameter? Parameter(string name)
        {
            BuiltInParameter value;
            return Enum.TryParse(name, out value) ? value : (BuiltInParameter?)null;
        }

        // ----- element data ----------------------------------------------------
        static readonly string[] LevelParameters =
        {
            "FAMILY_LEVEL_PARAM", "INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM",
            "INSTANCE_REFERENCE_LEVEL_PARAM", "SCHEDULE_LEVEL_PARAM"
        };

        public static string LevelName(Document doc, Element element)
        {
            ElementId levelId = element.LevelId;
            if (!IsValid(levelId))
            {
                foreach (string name in LevelParameters)
                {
                    BuiltInParameter? bip = Parameter(name);
                    if (bip == null) continue;
                    Parameter p = element.get_Parameter(bip.Value);
                    if (p != null && p.HasValue && p.StorageType == StorageType.ElementId
                        && IsValid(p.AsElementId()))
                    {
                        levelId = p.AsElementId();
                        break;
                    }
                }
            }
            if (!IsValid(levelId)) return "(No level)";
            Element level = doc.GetElement(levelId);
            return level != null ? level.Name : "(No level)";
        }

        public static void FamilyAndType(Document doc, Element element,
                                         out string family, out string type)
        {
            Element elementType = doc.GetElement(element.GetTypeId());
            if (elementType == null) { family = "(No family)"; type = "(No type)"; return; }
            ElementType et = elementType as ElementType;
            family = et != null && !string.IsNullOrEmpty(et.FamilyName) ? et.FamilyName : "(System family)";
            Parameter p = elementType.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM);
            type = p != null && !string.IsNullOrEmpty(p.AsString()) ? p.AsString() : "(No type)";
        }

        public static string Text(Parameter p)
        {
            if (p == null || !p.HasValue) return "";
            string value = p.StorageType == StorageType.String ? p.AsString() : p.AsValueString();
            return value ?? "";
        }

        public static string PanelName(Element element)
        {
            Parameter p = element.get_Parameter(BuiltInParameter.RBS_ELEC_PANEL_NAME)
                          ?? element.LookupParameter("Panel Name");
            return p == null ? null : (p.AsString() ?? "");
        }

        public static bool IsSecondaryDesignOption(Element element)
        {
            try
            {
                DesignOption option = element.DesignOption;
                return option != null && !option.IsPrimary;
            }
            catch { return false; }
        }

        public static bool IsDemolished(Element element)
        {
            Parameter p = element.get_Parameter(BuiltInParameter.PHASE_DEMOLISHED);
            return p != null && IsValid(p.AsElementId());
        }

        public static HashSet<long> IdsInView(Document doc, View view)
        {
            return new HashSet<long>(new FilteredElementCollector(doc, view.Id)
                .WhereElementIsNotElementType().ToElementIds().Select(IdValue));
        }

        public static bool ViewCanCollect(Document doc)
        {
            try { new FilteredElementCollector(doc, doc.ActiveView.Id); return true; }
            catch { return false; }
        }

        // ----- 3D preview view -------------------------------------------------
        public static ElementId SolidFillId(Document doc)
        {
            foreach (FillPatternElement fp in new FilteredElementCollector(doc).OfClass(typeof(FillPatternElement)))
                if (fp.GetFillPattern().IsSolidFill) return fp.Id;
            return ElementId.InvalidElementId;
        }

        public static string PreviewViewName(Document doc, string prefix)
        {
            string user = "";
            try { user = doc.Application.Username; } catch { }
            return string.IsNullOrEmpty(user) ? prefix : prefix + " - " + user;
        }

        public static View3D FindOrCreate3DView(Document doc, string name)
        {
            foreach (View3D v in new FilteredElementCollector(doc).OfClass(typeof(View3D)))
                if (!v.IsTemplate && v.Name == name) return v;
            ViewFamilyType type = new FilteredElementCollector(doc).OfClass(typeof(ViewFamilyType))
                .Cast<ViewFamilyType>().FirstOrDefault(t => t.ViewFamily == ViewFamily.ThreeDimensional);
            if (type == null) throw new InvalidOperationException("No 3D view type exists in this project.");
            View3D view = View3D.CreateIsometric(doc, type.Id);
            try { view.Name = name; }
            catch { view.Name = name + " (" + IdValue(view.Id) + ")"; }
            return view;
        }

        /// <summary>Undo everything an earlier run did to the preview view.</summary>
        public static void ResetView(Document doc, View3D view)
        {
            if (IsValid(view.ViewTemplateId)) view.ViewTemplateId = ElementId.InvalidElementId;
            if (view.IsTemporaryHideIsolateActive())
                view.DisableTemporaryViewMode(TemporaryViewMode.TemporaryHideIsolate);
            view.IsSectionBoxActive = false;
            doc.Regenerate();
            var clean = new OverrideGraphicSettings();
            foreach (ElementId id in new FilteredElementCollector(doc, view.Id)
                         .WhereElementIsNotElementType().ToElementIds())
                view.SetElementOverrides(id, clean);
            try
            {
                view.DetailLevel = ViewDetailLevel.Fine;
                view.DisplayStyle = DisplayStyle.ShadingWithEdges;
            }
            catch { }
        }

        public static OverrideGraphicSettings ColourOverride(Color colour, ElementId solidId)
        {
            var s = new OverrideGraphicSettings();
            s.SetProjectionLineColor(colour);
            s.SetProjectionLineWeight(6);
            s.SetCutLineColor(colour);
            if (IsValid(solidId))
            {
                s.SetSurfaceForegroundPatternId(solidId);
                s.SetSurfaceForegroundPatternColor(colour);
                s.SetCutForegroundPatternId(solidId);
                s.SetCutForegroundPatternColor(colour);
            }
            return s;
        }

        public static void ShowCategories(Document doc, View view, IEnumerable<BuiltInCategory> categories)
        {
            foreach (BuiltInCategory bic in categories)
            {
                Category c = Autodesk.Revit.DB.Category.GetCategory(doc, bic);
                if (c != null && view.CanCategoryBeHidden(c.Id)) view.SetCategoryHidden(c.Id, false);
            }
        }

        /// <summary>Isolate (or halftone everything else) and box in the elements.</summary>
        public static void FocusElements(Document doc, View3D view, ICollection<ElementId> ids,
                                         bool isolate, bool sectionBox)
        {
            if (isolate)
            {
                view.IsolateElementsTemporary(ids);
            }
            else
            {
                var wanted = new HashSet<long>(ids.Select(IdValue));
                var halftone = new OverrideGraphicSettings();
                halftone.SetHalftone(true);
                foreach (ElementId id in new FilteredElementCollector(doc, view.Id)
                             .WhereElementIsNotElementType().ToElementIds())
                    if (!wanted.Contains(IdValue(id))) view.SetElementOverrides(id, halftone);
            }
            if (!sectionBox) return;
            BoundingBoxXYZ box = CombinedBox(ids.Select(doc.GetElement), MmToFeet(1000));
            if (box != null)
            {
                view.SetSectionBox(box);
                view.IsSectionBoxActive = true;
            }
        }

        public static BoundingBoxXYZ CombinedBox(IEnumerable<Element> elements, double padding)
        {
            XYZ low = null, high = null;
            foreach (Element e in elements)
            {
                BoundingBoxXYZ b = e == null ? null : e.get_BoundingBox(null);
                if (b == null) continue;
                low = low == null ? b.Min : new XYZ(Math.Min(low.X, b.Min.X), Math.Min(low.Y, b.Min.Y), Math.Min(low.Z, b.Min.Z));
                high = high == null ? b.Max : new XYZ(Math.Max(high.X, b.Max.X), Math.Max(high.Y, b.Max.Y), Math.Max(high.Z, b.Max.Z));
            }
            if (low == null) return null;
            var pad = new XYZ(padding, padding, padding);
            return new BoundingBoxXYZ { Min = low - pad, Max = high + pad };
        }

        public static void OpenAndZoom(Autodesk.Revit.UI.UIDocument uidoc, View view,
                                       ICollection<ElementId> select)
        {
            uidoc.ActiveView = view;
            if (select != null) uidoc.Selection.SetElementIds(select);
            foreach (Autodesk.Revit.UI.UIView uiView in uidoc.GetOpenUIViews())
                if (uiView.ViewId == view.Id) { uiView.ZoomToFit(); break; }
        }

        // ----- electrical -----------------------------------------------------
        public static ISet<ElectricalSystem> ElectricalSystems(FamilyInstance fi)
        {
            try
            {
                MEPModel model = fi.MEPModel;
                if (model == null) return new HashSet<ElectricalSystem>();
                return model.GetElectricalSystems() ?? new HashSet<ElectricalSystem>();
            }
            catch { return new HashSet<ElectricalSystem>(); }
        }
    }
}
