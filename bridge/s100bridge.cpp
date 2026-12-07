// s100bridge: the OpenS100 view behind a C interface (s100bridge.h).
#include "s100bridge.h"

#include <GISLibrary/GISLibrary.h>
#include <GISLibrary/SkiaViewFrame.h>
#include <GeoMetryLibrary/ENCCommon.h>
#include <GeoMetryLibrary/GeoCommonFuc.h>
#include <PortrayalCatalogue/Context.h>
#include <PortrayalCatalogue/ContextParameter.h>
#include <PortrayalCatalogue/PortrayalCatalogue.h>

#include <algorithm>
#include <cstring>
#include <exception>
#include <filesystem>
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

	s100q_view()
	{
		making.reset();
	}
};

int s100q_api_version(void)
{
	return 1;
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
