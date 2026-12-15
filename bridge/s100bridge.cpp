// s100bridge: the OpenS100 view behind a C interface (s100bridge.h).
#include "s100bridge.h"

#include <FeatureCatalog/FeatureCatalogue.h>
#include <GISLibrary/CoverageDataset.h>
#include <GISLibrary/DisplayListJson.h>
#include <GISLibrary/GISLibrary.h>
#include <GISLibrary/Layer.h>
#include <GISLibrary/LayerManager.h>
#include <GISLibrary/PCOutputSchemaManager.h>
#include <GISLibrary/S100Layer.h>
#include <GISLibrary/S100SpatialObject.h>
#include <GISLibrary/SENC_DisplayList.h>
#include <GISLibrary/SENC_Instruction.h>
#include <GISLibrary/SENC_PointInstruction.h>
#include <GISLibrary/SENC_SpatialReference.h>
#include <GISLibrary/SENC_VectorPoint.h>
#include <GISLibrary/SGeometricFuc.h>
#include <GISLibrary/SMultiPoint.h>
#include <GISLibrary/SkiaViewFrame.h>
#include <GeoMetryLibrary/ENCCommon.h>
#include <GeoMetryLibrary/GeoCommonFuc.h>
#include <PortrayalCatalogue/Context.h>
#include <PortrayalCatalogue/ContextParameter.h>
#include <PortrayalCatalogue/PortrayalCatalogue.h>

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <exception>
#include <filesystem>
#include <list>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <string>
#include <system_error>
#include <vector>

namespace
{
	// The radius of the sphere of EPSG:3857: a world unit of OpenS100's Mercator is a radian of it.
	constexpr double kRadius = 6378137.0;

	// One call at a time: the display settings, the projection and the size of a pixel are those
	// of the process.
	std::recursive_mutex gate;
	thread_local std::string lastError;
	std::filesystem::path workDirectory;

	// What the display settings of the process were before any view changed them.
	struct Display
	{
		GeoMetryLibrary::ColorTable palette = ENCCommon::m_eColorTable;
		GeoMetryLibrary::DisplayModeTable mode = ENCCommon::DISPLAY_MODE;
		bool text = ENCCommon::TEXTOUT;
		bool fullSectors = ENCCommon::FULL_SECTORS;
		bool applyScaleMin = ENCCommon::APPLY_SCALE_MIN;
		double safetyContour = ENCCommon::SAFETY_CONTOUR;
		double shallowContour = ENCCommon::SHALLOW_CONTOUR;
		double deepContour = ENCCommon::DEEP_CONTOUR;
		float symbolScale = ENCCommon::DISPLAY_SYMBOL_SCALE;
		int fontSize = ENCCommon::DISPLAY_FONT_SIZE;
		std::string fontName = ENCCommon::DISPLAY_FONT_NAME;
	};

	const Display& Defaults()
	{
		static const Display defaults;
		return defaults;
	}

	void Apply(const Display& display)
	{
		ENCCommon::m_eColorTable = display.palette;
		ENCCommon::DISPLAY_MODE = display.mode;
		ENCCommon::TEXTOUT = display.text;
		ENCCommon::FULL_SECTORS = display.fullSectors;
		ENCCommon::APPLY_SCALE_MIN = display.applyScaleMin;
		ENCCommon::SAFETY_CONTOUR = display.safetyContour;
		ENCCommon::SHALLOW_CONTOUR = display.shallowContour;
		ENCCommon::DEEP_CONTOUR = display.deepContour;
		ENCCommon::DISPLAY_SYMBOL_SCALE = display.symbolScale;
		ENCCommon::DISPLAY_FONT_SIZE = display.fontSize;
		ENCCommon::DISPLAY_FONT_NAME = display.fontName;
	}

	std::filesystem::path PathOf(const char* utf8)
	{
		const std::string text(utf8 ? utf8 : "");
		if (text.empty())
		{
			throw std::invalid_argument("a path is empty");
		}
		return std::filesystem::path(std::u8string(text.begin(), text.end()));
	}

	std::string Utf8(const std::filesystem::path& path)
	{
		const auto text = path.generic_u8string();
		return std::string(text.begin(), text.end());
	}

	// OpenS100 writes the working files of the XSLT rules in ../TEMP of the current directory.
	// While a view reads or portrays, the current directory is <work directory>/run, so those
	// files are in <work directory>/TEMP; it is put back after.
	class WorkDirectory
	{
	public:
		WorkDirectory()
		{
			if (workDirectory.empty())
			{
				return;
			}
			std::error_code error;
			before = std::filesystem::current_path(error);
			if (error)
			{
				before.clear();
				return;
			}
			std::filesystem::create_directories(workDirectory / "run", error);
			std::filesystem::create_directories(workDirectory / "TEMP", error);
			std::filesystem::current_path(workDirectory / "run", error);
			if (error)
			{
				before.clear();
			}
		}
		~WorkDirectory()
		{
			if (!before.empty())
			{
				std::error_code ignored;
				std::filesystem::current_path(before, ignored);
			}
		}
		WorkDirectory(const WorkDirectory&) = delete;
		WorkDirectory& operator=(const WorkDirectory&) = delete;

	private:
		std::filesystem::path before;
	};

	bool Boolean(const std::string& value)
	{
		if (value == "true" || value == "1")
		{
			return true;
		}
		if (value == "false" || value == "0")
		{
			return false;
		}
		throw std::invalid_argument("\"" + value + "\" must be true or false");
	}

	double Number(const std::string& value)
	{
		std::size_t read = 0;
		const double number = std::stod(value, &read);
		if (read != value.size())
		{
			throw std::invalid_argument("\"" + value + "\" must be a number");
		}
		return number;
	}

	// Runs what a function of the interface does, with the gate held; an exception is its failure.
	template <typename Work>
	int Guarded(Work&& work)
	{
		lastError.clear();
		try
		{
			const std::lock_guard<std::recursive_mutex> held(gate);
			return work();
		}
		catch (const std::exception& error)
		{
			lastError = error.what();
		}
		catch (...)
		{
			lastError = "an error that has no message";
		}
		return 0;
	}

	int Fail(std::string message)
	{
		lastError = std::move(message);
		return 0;
	}

	// The pick report, written as JSON.

	// The value of an attribute whose value is not known (unknownAttributeValueString of the
	// portrayal rules).
	constexpr const char* kUnknownValue = "13BD40516CF742E886D5B4125DBB89742A043D0050E44B568CBB1FDDA8B464FF";

	std::string Quoted(const std::string& text)
	{
		std::string quoted = "\"";
		for (const char character : text)
		{
			const auto byte = static_cast<unsigned char>(character);
			switch (character)
			{
			case '"': quoted += "\\\""; break;
			case '\\': quoted += "\\\\"; break;
			case '\n': quoted += "\\n"; break;
			case '\r': quoted += "\\r"; break;
			case '\t': quoted += "\\t"; break;
			default:
				if (byte < 0x20)
				{
					char escape[8];
					std::snprintf(escape, sizeof escape, "\\u%04x", byte);
					quoted += escape;
				}
				else
				{
					quoted += character;
				}
			}
		}
		return quoted + "\"";
	}

	std::string Member(const char* name, const std::string& value)
	{
		return Quoted(name) + ":" + Quoted(value);
	}

	std::string Degrees(double value)
	{
		char text[32];
		std::snprintf(text, sizeof text, "%.7f", value);
		return text;
	}

	std::string Joined(const std::vector<std::string>& items)
	{
		std::string joined = "[";
		for (std::size_t i = 0; i < items.size(); i++)
		{
			joined += (i ? "," : "") + items[i];
		}
		return joined + "]";
	}

	// An attribute of a feature or an information type, with the names of the feature catalogue.
	std::string AttributeJson(GF::ThematicAttributeType* attribute, FeatureCatalogue* catalogue)
	{
		const std::string code = attribute->GetCode();
		if (attribute->IsSimple())
		{
			std::string value = attribute->GetValue();
			// What a dataset has for a value that is not known, as the portrayal rules are given it.
			const bool unknown = value == kUnknownValue;
			if (unknown)
			{
				value.clear();
			}
			std::string name;
			std::string label;
			if (auto* described = catalogue ? catalogue->GetSimpleAttribute(code) : nullptr)
			{
				name = described->GetName();
				if (described->GetValueType() == FCD::S100_CD_AttributeValueType::enumeration && !value.empty())
				{
					char* end = nullptr;
					const long listed = std::strtol(value.c_str(), &end, 10);
					if (end && *end == 0)
					{
						if (auto* entry = described->GetListedValue(static_cast<int>(listed)))
						{
							label = entry->GetLabel();
						}
					}
				}
			}
			return "{" + Member("code", code) + "," + Member("name", name) + "," + Member("value", value)
				+ "," + Member("label", label) + (unknown ? ",\"unknown\":true" : "") + "}";
		}

		std::string name;
		if (auto* described = catalogue ? catalogue->GetComplexAttribute(code) : nullptr)
		{
			name = described->GetName();
		}
		std::vector<std::string> carried;
		if (auto* complex = dynamic_cast<GF::ComplexAttributeType*>(attribute))
		{
			for (int i = 0; i < complex->GetSubAttributeCount(); i++)
			{
				if (auto* sub = complex->GetSubAttribute(i))
				{
					carried.push_back(AttributeJson(sub, catalogue));
				}
			}
		}
		return "{" + Member("code", code) + "," + Member("name", name) + ",\"attributes\":" + Joined(carried) + "}";
	}

	std::string AttributesJson(GF::ObjectType* object, FeatureCatalogue* catalogue)
	{
		std::vector<std::string> attributes;
		for (int i = 0; i < object->GetAttributeCount(); i++)
		{
			if (auto* attribute = object->GetAttribute(i))
			{
				attributes.push_back(AttributeJson(attribute, catalogue));
			}
		}
		return Joined(attributes);
	}

	const char* GeometryName(SGeometryType type)
	{
		switch (type)
		{
		case SGeometryType::Point: return "Point";
		case SGeometryType::MultiPoint: return "MultiPoint";
		case SGeometryType::Curve: return "Curve";
		case SGeometryType::CompositeCurve: return "CompositeCurve";
		case SGeometryType::Surface: return "Surface";
		case SGeometryType::Coverage: return "Coverage";
		default: return "";
		}
	}

	// Whether the geometry is at the point: in the box about it, or a surface that holds it.
	bool Picked(SGeometry* geometry, MBR& box, double x, double y)
	{
		if (!MBR::CheckOverlap(box, geometry->m_mbr))
		{
			return false;
		}
		switch (geometry->GetType())
		{
		case SGeometryType::Point:
		{
			auto* point = static_cast<SPoint*>(geometry);
			return box.PtInMBR(point->x, point->y);
		}
		case SGeometryType::MultiPoint:
		{
			auto* points = static_cast<SMultiPoint*>(geometry);
			for (int i = 0; i < points->GetNumPoints(); i++)
			{
				if (box.PtInMBR(points->GetX(i), points->GetY(i)))
				{
					return true;
				}
			}
			return false;
		}
		case SGeometryType::Curve:
		{
			SSurface area(&box);
			return SGeometricFuc::overlap(static_cast<SCurve*>(geometry), &area) == 1;
		}
		case SGeometryType::CompositeCurve:
		{
			SSurface area(&box);
			return SGeometricFuc::overlap(static_cast<SCompositeCurve*>(geometry), &area) == 1;
		}
		case SGeometryType::Surface:
			return SGeometricFuc::inside(x, y, static_cast<SSurface*>(geometry)) == 1;
		default:
			return false;
		}
	}

	// A position of a geometry (world coordinates) as [longitude, latitude].
	std::string Position(double x, double y)
	{
		inverseProjection(x, y);
		return "[" + Degrees(x) + "," + Degrees(y) + "]";
	}

	// The lines of a curve, one part for every curve it is made of.
	void CurveParts(SAbstractCurve* curve, std::vector<std::string>& parts)
	{
		if (!curve)
		{
			return;
		}
		if (auto* composite = dynamic_cast<SCompositeCurve*>(curve))
		{
			for (auto* part : composite->GetCurveList())
			{
				CurveParts(part, parts);
			}
			return;
		}
		std::vector<std::string> positions;
		for (int i = 0; i < curve->getNumPoint(); i++)
		{
			positions.push_back(Position(curve->GetX(i), curve->GetY(i)));
		}
		if (!positions.empty())
		{
			parts.push_back(Joined(positions));
		}
	}

	// The shape of a geometry: { "type": "point" | "line" | "polygon", "parts": [ [ [lon, lat] ... ] ... ] }.
	std::string ShapeJson(SGeometry* geometry)
	{
		const char* type = "";
		std::vector<std::string> parts;
		switch (geometry->GetType())
		{
		case SGeometryType::Point:
		{
			auto* point = static_cast<SPoint*>(geometry);
			type = "point";
			parts.push_back("[" + Position(point->x, point->y) + "]");
			break;
		}
		case SGeometryType::MultiPoint:
		{
			auto* points = static_cast<SMultiPoint*>(geometry);
			std::vector<std::string> positions;
			for (int i = 0; i < points->GetNumPoints(); i++)
			{
				positions.push_back(Position(points->GetX(i), points->GetY(i)));
			}
			type = "point";
			parts.push_back(Joined(positions));
			break;
		}
		case SGeometryType::Curve:
		case SGeometryType::CompositeCurve:
			type = "line";
			CurveParts(static_cast<SAbstractCurve*>(geometry), parts);
			break;
		case SGeometryType::Surface:
		{
			// A part is a ring: the first is the outer one.
			auto* surface = static_cast<SSurface*>(geometry);
			type = "polygon";
			const int count = surface->getNumPoint();
			for (int part = 0; part < surface->GetNumPart(); part++)
			{
				const int first = surface->getPart(part);
				const int next = part + 1 < surface->GetNumPart() ? surface->getPart(part + 1) : count;
				std::vector<std::string> positions;
				for (int i = (std::max)(first, 0); i < next && i < count; i++)
				{
					positions.push_back(Position(surface->GetX(i), surface->GetY(i)));
				}
				if (!positions.empty())
				{
					parts.push_back(Joined(positions));
				}
			}
			break;
		}
		default:
			break;
		}
		return "{" + Member("type", type) + ",\"parts\":" + Joined(parts) + "}";
	}

	// The curves of the dataset a geometry is made of.
	std::list<SCurve*> CurvesOf(SGeometry* geometry)
	{
		std::list<SCurve*> curves;
		switch (geometry->GetType())
		{
		case SGeometryType::Surface:
			static_cast<SSurface*>(geometry)->GetCurveList(curves);
			break;
		case SGeometryType::CompositeCurve:
			static_cast<SCompositeCurve*>(geometry)->GetCurveList(curves);
			break;
		case SGeometryType::Curve:
			curves.push_back(static_cast<SCurve*>(geometry));
			break;
		default:
			break;
		}
		return curves;
	}

	// The curves of the instruction that say which curves of the feature it is for.
	std::vector<SCurve*> ReferredCurves(SENC_Instruction& instruction, const std::list<SCurve*>& curves)
	{
		std::vector<SCurve*> referred;
		for (const auto* reference : instruction.spatialReference)
		{
			if (reference->RCNM != 120)
			{
				continue;
			}
			for (auto* curve : curves)
			{
				if (curve && static_cast<unsigned int>(curve->GetRCID()) == reference->reference)
				{
					referred.push_back(curve);
					break;
				}
			}
		}
		return referred;
	}

	// What a line instruction draws, as OpenS100's painter chooses it: the curves it refers to, or
	// all the curves of the feature (the boundary of a surface); a masked curve is not drawn.
	std::string LineShape(SENC_Instruction& instruction, SGeometry* geometry)
	{
		const auto curves = CurvesOf(geometry);
		std::vector<SCurve*> drawn;
		if (geometry->GetType() == SGeometryType::Curve || instruction.spatialReference.empty())
		{
			drawn.assign(curves.begin(), curves.end());
		}
		else
		{
			drawn = ReferredCurves(instruction, curves);
		}
		std::vector<std::string> parts;
		for (auto* curve : drawn)
		{
			if (curve && !curve->GetMasking())
			{
				CurveParts(curve, parts);
			}
		}
		return "{" + Member("type", "line") + ",\"parts\":" + Joined(parts) + "}";
	}

	// Where a point or a text instruction is drawn, as SENC_PointInstruction::GetDrawPoints and
	// SENC_TextInstruction::GetDrawPoints choose it: the middle of the curves it refers to, the
	// point given with it, the points of the feature or the one point OpenS100 has for a curve
	// or a surface.
	std::string PlaceShape(SENC_Instruction& instruction, SGeometry* geometry, bool text)
	{
		std::vector<std::string> positions;
		const bool surfaceOrComposite = geometry->GetType() == SGeometryType::Surface
			|| geometry->GetType() == SGeometryType::CompositeCurve;
		if (!instruction.spatialReference.empty() && surfaceOrComposite)
		{
			for (auto* curve : ReferredCurves(instruction, CurvesOf(geometry)))
			{
				auto middle = curve->getCenterPoint();
				positions.push_back(Position(middle.GetX(), middle.GetY()));
			}
		}
		if (!text || instruction.spatialReference.empty())
		{
			auto* point = text ? nullptr : static_cast<SENC_PointInstruction&>(instruction).vectorPoint;
			if (point)
			{
				// Given in degrees.
				positions.push_back("[" + Degrees(point->GetX()) + "," + Degrees(point->GetY()) + "]");
			}
			else if (geometry->GetType() == SGeometryType::MultiPoint && !text)
			{
				auto* points = static_cast<SMultiPoint*>(geometry);
				for (int i = 0; i < points->GetNumPoints(); i++)
				{
					positions.push_back(Position(points->GetX(i), points->GetY(i)));
				}
			}
			else
			{
				positions.push_back(Position(geometry->GetX(), geometry->GetY()));
			}
		}
		return "{" + Member("type", "point") + ",\"parts\":[" + Joined(positions) + "]}";
	}

	// A drawing instruction with the shape it is drawn on: { "instruction": {...}, "shape": {...} }.
	// The shape of an augmented ray or path is the point it is drawn about. It is null for what
	// has none (a null instruction, a feature with no geometry).
	std::string InstructionJson(SENC_Instruction& instruction)
	{
		std::string shape = "null";
		auto* geometry = instruction.fr ? instruction.fr->GetGeometry() : nullptr;
		if (geometry)
		{
			switch (instruction.type)
			{
			case 1:
				shape = PlaceShape(instruction, geometry, false);
				break;
			case 2:
				shape = LineShape(instruction, geometry);
				break;
			case 3:
				if (geometry->GetType() == SGeometryType::Surface)
				{
					shape = ShapeJson(geometry);
				}
				break;
			case 5:
				shape = PlaceShape(instruction, geometry, true);
				break;
			case 7:
			case 8:
				// A ray or a path about a point feature: where that point is.
				if (geometry->GetType() == SGeometryType::Point)
				{
					shape = ShapeJson(geometry);
				}
				break;
			default:
				break;
			}
		}
		return "{" + Member("code", pugi::as_utf8(instruction.code)) + ",\"instruction\":"
			+ GISLibrary::InstructionToJson(instruction) + ",\"shape\":" + shape + "}";
	}

	// Where a feature is in the list: points, then curves, then surfaces from the smallest.
	struct PickedFeature
	{
		int rank = 0;
		double area = 0;
		std::string json;
	};

	std::string FeatureJson(S100SpatialObject* dataset, GF::FeatureType* feature, FeatureCatalogue* catalogue,
		const std::string& datasetName)
	{
		const std::string id = feature->GetID();
		std::string code = pugi::as_utf8(dataset->GetFeatureTypeCodeByID(id));
		if (code.empty())
		{
			code = feature->GetCode();
		}
		std::string name;
		if (auto* described = catalogue ? catalogue->GetFeatureType(code) : nullptr)
		{
			name = described->GetName();
		}

		std::vector<std::string> information;
		for (int i = 0; i < feature->GetInformationRelationCount(); i++)
		{
			auto relation = feature->getInformationAssociation(i);
			const std::string target = relation.GetInformationID();
			std::string targetCode = pugi::as_utf8(dataset->GetInformationTypeCodeByID(target));
			std::string targetName;
			std::string attributes = "[]";
			if (auto* described = catalogue && !targetCode.empty() ? catalogue->GetInformationType(targetCode) : nullptr)
			{
				targetName = described->GetName();
			}
			if (auto* record = dataset->GetInformationType(target))
			{
				attributes = AttributesJson(record, catalogue);
			}
			information.push_back("{" + Member("association", relation.GetCode()) + "," + Member("role", relation.GetRole())
				+ "," + Member("id", target) + "," + Member("code", targetCode) + "," + Member("name", targetName)
				+ ",\"attributes\":" + attributes + "}");
		}

		std::vector<std::string> associations;
		for (int i = 0; i < feature->GetFeatureRelationCount(); i++)
		{
			auto relation = feature->getFeatureAssociation(i);
			const std::string target = relation.GetFeatureID();
			const std::string targetCode = pugi::as_utf8(dataset->GetFeatureTypeCodeByID(target));
			std::string targetName;
			if (auto* described = catalogue && !targetCode.empty() ? catalogue->GetFeatureType(targetCode) : nullptr)
			{
				targetName = described->GetName();
			}
			associations.push_back("{" + Member("association", relation.GetCode()) + "," + Member("role", relation.GetRole())
				+ "," + Member("id", target) + "," + Member("code", targetCode) + "," + Member("name", targetName) + "}");
		}

		return "{" + Member("dataset", datasetName) + ",\"product\":" + std::to_string(dataset->GetProductNumber())
			+ "," + Member("id", id) + "," + Member("code", code) + "," + Member("name", name)
			+ "," + Member("geometry", GeometryName(feature->geometry->GetType()))
			+ ",\"attributes\":" + AttributesJson(feature, catalogue)
			+ ",\"information\":" + Joined(information)
			+ ",\"associations\":" + Joined(associations) + "}";
	}
}

struct s100q_view
{
	// The view makes ../TEMP of the current directory when it is made.
	std::unique_ptr<WorkDirectory> making = std::make_unique<WorkDirectory>();
	CGISLibraryApp app;
	GISLibrary::SkiaViewFrame frame;
	std::vector<PortrayalCatalogue*> catalogues;
	Display display = Defaults();
	std::optional<GeoMetryLibrary::ColorTable> paletteOfCatalogues;
	std::string contextText;
	std::string pickText;
	std::string shapeText;
	std::string instructionsText;

	s100q_view()
	{
		making.reset();
	}
};

int s100q_api_version(void)
{
	return 4;
}

const char* s100q_error(void)
{
	return lastError.c_str();
}

int s100q_set_work_directory(const char* directory)
{
	return Guarded([&] {
		workDirectory = std::filesystem::absolute(PathOf(directory));
		std::error_code error;
		std::filesystem::create_directories(workDirectory, error);
		if (error)
		{
			const std::string where = Utf8(workDirectory);
			workDirectory.clear();
			return Fail("cannot make the work directory " + where);
		}
		return 1;
	});
}

s100q_view* s100q_open(void)
{
	s100q_view* view = nullptr;
	Guarded([&] {
		Defaults();
		SetMapProjection(MapProjection::Mercator);
		view = new s100q_view();
		return 1;
	});
	return view;
}

void s100q_close(s100q_view* view)
{
	Guarded([&] {
		delete view;
		return 1;
	});
}

int s100q_add_catalogue(s100q_view* view, const char* feature_catalogue, const char* portrayal_catalogue)
{
	return Guarded([&] {
		if (!view)
		{
			return Fail("no view");
		}
		const auto features = PathOf(feature_catalogue);
		const auto portrayal = PathOf(portrayal_catalogue);
		if (!view->app.GetCatalogManager()->addFC(features.wstring()))
		{
			return Fail("cannot read the feature catalogue " + Utf8(features));
		}
		auto* catalogue = view->app.GetCatalogManager()->addPC(portrayal.wstring());
		if (!catalogue)
		{
			return Fail("cannot read the portrayal catalogue " + Utf8(portrayal));
		}
		view->catalogues.push_back(catalogue);
		view->paletteOfCatalogues.reset();
		return 1;
	});
}

int s100q_set_context(s100q_view* view, const char* name, const char* value)
{
	return Guarded([&] {
		if (!view || !name || !value)
		{
			return Fail("no view, name or value");
		}
		int taken = 0;
		for (auto* catalogue : view->catalogues)
		{
			auto* context = catalogue->GetContext();
			auto* parameter = context ? context->GetContextParameter(std::string(name)) : nullptr;
			if (parameter)
			{
				parameter->setValue(std::string(value));
				taken++;
			}
		}
		if (taken == 0)
		{
			return Fail(std::string("no portrayal catalogue of the view has the context parameter \"") + name + "\"");
		}
		return taken;
	});
}

const char* s100q_context(s100q_view* view)
{
	if (!view)
	{
		return "";
	}
	Guarded([&] {
		view->contextText.clear();
		for (auto* catalogue : view->catalogues)
		{
			auto* context = catalogue->GetContext();
			for (int i = 0; context && i < context->GetCountOfParameter(); i++)
			{
				if (auto* parameter = context->GetContextParameter(i))
				{
					const std::string value = parameter->getValue();
					view->contextText += parameter->GetId() + "=" + (value.empty() ? parameter->GetDefault() : value) + "\n";
				}
			}
		}
		return 1;
	});
	return view->contextText.c_str();
}

int s100q_portray(s100q_view* view)
{
	return Guarded([&] {
		if (!view)
		{
			return Fail("no view");
		}
		const WorkDirectory work;
		Apply(view->display);
		view->app.S101RebuildPortrayal();
		return 1;
	});
}

int s100q_add_dataset(s100q_view* view, const char* path)
{
	return Guarded([&] {
		if (!view)
		{
			return Fail("no view");
		}
		const auto dataset = PathOf(path);
		if (!std::filesystem::exists(dataset))
		{
			return Fail("there is no file " + Utf8(dataset));
		}
		const WorkDirectory work;
		Apply(view->display);
		if (!view->app.AddLayer(std::filesystem::absolute(dataset).wstring()))
		{
			return Fail("cannot open the dataset " + Utf8(dataset));
		}
		return 1;
	});
}

int s100q_extent(s100q_view* view, double* xmin, double* ymin, double* xmax, double* ymax)
{
	return Guarded([&] {
		if (!view || !xmin || !ymin || !xmax || !ymax)
		{
			return Fail("no view, or nowhere to put the range");
		}
		const MBR* range = view->app.GetMBR();
		if (!range || range->xmin > range->xmax || range->ymin > range->ymax)
		{
			return Fail("the view has no dataset");
		}
		*xmin = range->xmin * kRadius;
		*ymin = range->ymin * kRadius;
		*xmax = range->xmax * kRadius;
		*ymax = range->ymax * kRadius;
		return 1;
	});
}

int s100q_set_display(s100q_view* view, const char* name, const char* value)
{
	return Guarded([&] {
		if (!view || !name || !value)
		{
			return Fail("no view, name or value");
		}
		const std::string key(name);
		const std::string text(value);
		Display& display = view->display;
		if (key == "palette")
		{
			if (text == "Day") display.palette = GeoMetryLibrary::ColorTable::Day;
			else if (text == "Dusk") display.palette = GeoMetryLibrary::ColorTable::Dusk;
			else if (text == "Night") display.palette = GeoMetryLibrary::ColorTable::Night;
			else return Fail("palette is \"" + text + "\"; it must be Day, Dusk or Night");
		}
		else if (key == "mode")
		{
			if (text == "base") display.mode = GeoMetryLibrary::DisplayModeTable::base;
			else if (text == "standard") display.mode = GeoMetryLibrary::DisplayModeTable::standard;
			else if (text == "all") display.mode = GeoMetryLibrary::DisplayModeTable::all;
			else return Fail("mode is \"" + text + "\"; it must be base, standard or all");
		}
		else if (key == "text") display.text = Boolean(text);
		else if (key == "fullSectors") display.fullSectors = Boolean(text);
		else if (key == "applyScaleMin") display.applyScaleMin = Boolean(text);
		else if (key == "safetyContour") display.safetyContour = Number(text);
		else if (key == "shallowContour") display.shallowContour = Number(text);
		else if (key == "deepContour") display.deepContour = Number(text);
		else if (key == "symbolScale") display.symbolScale = static_cast<float>(Number(text));
		else if (key == "fontSize") display.fontSize = static_cast<int>(Number(text));
		else if (key == "fontName") display.fontName = text;
		else return Fail("there is no display setting \"" + key + "\"");
		return 1;
	});
}

int s100q_render(s100q_view* view, double xmin, double ymin, double xmax, double ymax,
	int width, int height, double dots_per_inch, uint8_t* pixels, size_t row_bytes, int* scale)
{
	return Guarded([&] {
		if (!view || !pixels)
		{
			return Fail("no view, or no pixels to draw on");
		}
		if (width < 1 || height < 1 || width > 16384 || height > 16384 || row_bytes < static_cast<size_t>(width) * 4)
		{
			return Fail("the picture must be 1 to 16384 pixels each way, a row at least 4 bytes a pixel");
		}
		if (!(xmin < xmax) || !(ymin < ymax))
		{
			return Fail("the range is empty");
		}

		Apply(view->display);
		if (dots_per_inch > 0)
		{
			SetDotsPerCM(dots_per_inch / 2.54);
		}
		if (view->paletteOfCatalogues != view->display.palette)
		{
			view->app.GetLayerManager()->ChangeS100ColorPalette(view->display.palette);
			view->paletteOfCatalogues = view->display.palette;
		}

		ScreenRect screen{};
		screen.right = width;
		screen.bottom = height;
		view->app.SetScreen(screen);
		view->app.SetMap(xmin / kRadius, ymin / kRadius, xmax / kRadius, ymax / kRadius);
		// The map range is given the shape of the picture (it has it already, but for rounding).
		view->app.SetViewMBR(screen);
		view->app.UpdateScale();

		view->frame.Draw(view->app);
		if (scale)
		{
			*scale = view->app.GetCurrentScale();
		}

		const GISLibrary::FramePixels drawn = view->frame.Pixels();
		for (int row = 0; row < height; row++)
		{
			std::memset(pixels + row * row_bytes, 0, static_cast<size_t>(width) * 4);
		}
		if (drawn.data)
		{
			const int rows = (std::min)(height, drawn.height);
			const size_t bytes = static_cast<size_t>((std::min)(width, drawn.width)) * 4;
			for (int row = 0; row < rows; row++)
			{
				std::memcpy(pixels + row * row_bytes, drawn.data + row * drawn.rowBytes, bytes);
			}
		}
		return 1;
	});
}

const char* s100q_pick(s100q_view* view, double x, double y, double tolerance)
{
	const int done = Guarded([&] {
		if (!view)
		{
			return Fail("no view");
		}
		// World coordinates: radians of the sphere.
		const double worldX = x / kRadius;
		const double worldY = y / kRadius;
		const double reach = (std::max)(tolerance, 0.0) / kRadius;
		MBR box(worldX - reach, worldY - reach, worldX + reach, worldY + reach);
		double longitude = worldX;
		double latitude = worldY;
		inverseProjection(longitude, latitude);

		std::vector<PickedFeature> features;
		std::vector<std::string> coverages;
		auto* layers = view->app.GetLayerManager();
		// From the topmost dataset down.
		for (int index = layers->LayerCount() - 1; index >= 0; index--)
		{
			auto* layer = layers->GetLayer(index);
			if (!layer || !layer->IsS100Layer())
			{
				continue;
			}
			auto* dataset = static_cast<S100Layer*>(layer)->GetS100SpatialObject();
			if (!dataset)
			{
				continue;
			}
			const std::string datasetName = pugi::as_utf8(layer->GetLayerName());

			if (auto* coverage = dynamic_cast<GISLibrary::CoverageDataset*>(dataset))
			{
				// A grid has no features to list: its values under the point.
				if (const auto section = coverage->PickAt({ .lon = longitude, .lat = latitude }))
				{
					std::vector<std::string> rows;
					for (const auto& [name, value] : section->rows)
					{
						rows.push_back("[" + Quoted(name) + "," + Quoted(value) + "]");
					}
					coverages.push_back("{" + Member("dataset", section->dataset) + "," + Member("product", section->product)
						+ "," + Member("title", section->title) + ",\"rows\":" + Joined(rows) + "}");
				}
				continue;
			}

			auto* catalogue = static_cast<S100Layer*>(layer)->GetFC();
			const std::size_t first = features.size();
			for (int i = 0; i < dataset->GetFeatureCount(); i++)
			{
				auto* feature = dataset->GetFeatureTypeByIndex(i);
				if (!feature || !feature->geometry || !Picked(feature->geometry, box, worldX, worldY))
				{
					continue;
				}
				PickedFeature picked;
				switch (feature->geometry->GetType())
				{
				case SGeometryType::Point:
				case SGeometryType::MultiPoint: picked.rank = 0; break;
				case SGeometryType::Surface: picked.rank = 2; break;
				default: picked.rank = 1; break;
				}
				const MBR& range = feature->geometry->m_mbr;
				picked.area = (range.xmax - range.xmin) * (range.ymax - range.ymin);
				picked.json = FeatureJson(dataset, feature, catalogue, datasetName);
				features.push_back(std::move(picked));
			}
			std::stable_sort(features.begin() + static_cast<std::ptrdiff_t>(first), features.end(),
				[](const PickedFeature& a, const PickedFeature& b) {
					return a.rank != b.rank ? a.rank < b.rank : (a.rank == 2 && a.area < b.area);
				});
		}

		std::vector<std::string> listed;
		for (auto& feature : features)
		{
			listed.push_back(std::move(feature.json));
		}
		view->pickText = "{\"longitude\":" + Degrees(longitude) + ",\"latitude\":" + Degrees(latitude)
			+ ",\"features\":" + Joined(listed) + ",\"coverages\":" + Joined(coverages) + "}";
		return 1;
	});
	return done ? view->pickText.c_str() : nullptr;
}

const char* s100q_geometry(s100q_view* view, const char* dataset, const char* id)
{
	const int done = Guarded([&] {
		if (!view || !dataset || !id)
		{
			return Fail("no view, dataset or feature");
		}
		auto* layers = view->app.GetLayerManager();
		for (int index = layers->LayerCount() - 1; index >= 0; index--)
		{
			auto* layer = layers->GetLayer(index);
			if (!layer || !layer->IsS100Layer() || pugi::as_utf8(layer->GetLayerName()) != dataset)
			{
				continue;
			}
			auto* object = static_cast<S100Layer*>(layer)->GetS100SpatialObject();
			auto* feature = object ? object->GetFeatureType(std::string(id)) : nullptr;
			if (feature && feature->geometry)
			{
				view->shapeText = ShapeJson(feature->geometry);
				return 1;
			}
		}
		return Fail(std::string("no feature ") + id + " with a geometry in " + dataset);
	});
	return done ? view->shapeText.c_str() : nullptr;
}

const char* s100q_instructions(s100q_view* view, const char* dataset)
{
	const int done = Guarded([&] {
		if (!view || !dataset)
		{
			return Fail("no view or dataset");
		}
		auto* layers = view->app.GetLayerManager();
		for (int index = layers->LayerCount() - 1; index >= 0; index--)
		{
			auto* layer = layers->GetLayer(index);
			if (!layer || !layer->IsS100Layer() || pugi::as_utf8(layer->GetLayerName()) != dataset)
			{
				continue;
			}
			auto* object = static_cast<S100Layer*>(layer)->GetS100SpatialObject();
			auto* output = object ? object->GetPCOutputManager() : nullptr;
			if (!output || !output->displayListSENC)
			{
				return Fail(std::string("no drawing instructions in ") + dataset + ": it is a coverage, or it is not portrayed");
			}
			std::string text = "[";
			bool first = true;
			for (auto& [key, instruction] : output->displayListSENC->displayInstructions)
			{
				if (!instruction)
				{
					continue;
				}
				if (!first)
				{
					text += ',';
				}
				first = false;
				text += InstructionJson(*instruction);
			}
			text += ']';
			view->instructionsText = std::move(text);
			return 1;
		}
		return Fail(std::string("no dataset ") + dataset);
	});
	return done ? view->instructionsText.c_str() : nullptr;
}
