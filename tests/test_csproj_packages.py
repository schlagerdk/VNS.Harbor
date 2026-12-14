"""lib/csproj_packages.py: a project's packages changed as text, never with dotnet (which root must not run on a project)"""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("csproj_packages", ROOT_DIR / "lib/csproj_packages.py")
packages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packages)

PROJECT = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
  </PropertyGroup>
  <!-- the site's packages -->
  <ItemGroup>
    <PackageReference Include="Umbraco.Cms" Version="17.0.0" />
    <PackageReference Include="uSync">
      <Version>17.0.0</Version>
    </PackageReference>
  </ItemGroup>
</Project>
"""


class CsprojPackagesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project = self.root / "Site.csproj"
        self.project.write_text(PROJECT)

    def text(self, path=None):
        with open(path or self.project, newline="") as stream:
            return stream.read()

    def test_a_version_is_changed_where_it_is(self):
        packages.set_package(self.project, "umbraco.cms", "17.1.0")
        packages.set_package(self.project, "uSync", "17.0.2")
        self.assertEqual(self.text(), PROJECT.replace('Version="17.0.0" />', 'Version="17.1.0" />').replace("<Version>17.0.0</Version>", "<Version>17.0.2</Version>"))

    def test_a_package_is_added_beside_the_others(self):
        packages.set_package(self.project, "VNS.Harbor", "18.3.1.4")
        self.assertIn('    </PackageReference>\n    <PackageReference Include="VNS.Harbor" Version="18.3.1.4" />\n  </ItemGroup>', self.text())

    def test_a_package_goes_with_the_projects_own_not_umbracos_icu(self):
        """VNS.Harbor went into the ItemGroup of Umbraco's ICU package, further down, after the last package of the file:
        it goes after the others in the first ItemGroup that has packages"""
        self.project.write_text(
            '<Project Sdk="Microsoft.NET.Sdk.Web">\n  <ItemGroup>\n    <PackageReference Include="Umbraco.Cms" Version="18.4.0" />\n'
            '    <PackageReference Include="VNS.Umbraco" Version="18.4.0" />\n  </ItemGroup>\n\n  <ItemGroup>\n    <Content Remove="_publish/**" />\n  </ItemGroup>\n\n'
            '  <!-- Force Windows to use ICU -->\n  <ItemGroup>\n    <PackageReference Include="Microsoft.ICU.ICU4C.Runtime" Version="72.1.0.3" />\n'
            '  </ItemGroup>\n</Project>\n')
        packages.set_package(self.project, "VNS.Harbor", "18.4.0.3")
        self.assertIn('    <PackageReference Include="VNS.Umbraco" Version="18.4.0" />\n    <PackageReference Include="VNS.Harbor" Version="18.4.0.3" />\n  </ItemGroup>\n\n  <ItemGroup>\n    <Content', self.text())
        self.assertEqual(self.text().count("VNS.Harbor"), 1)

    def test_a_project_without_packages_gets_an_item_group(self):
        self.project.write_text('<Project Sdk="Microsoft.NET.Sdk.Web">\r\n  <PropertyGroup>\r\n  </PropertyGroup>\r\n</Project>\r\n')
        packages.set_package(self.project, "Example", "1.0.0")
        self.assertEqual(self.text(), '<Project Sdk="Microsoft.NET.Sdk.Web">\r\n  <PropertyGroup>\r\n  </PropertyGroup>\r\n'
                         '  <ItemGroup>\r\n    <PackageReference Include="Example" Version="1.0.0" />\r\n  </ItemGroup>\r\n</Project>\r\n')

    def test_remove_takes_the_whole_element_and_its_line(self):
        packages.remove_package(self.project, "uSync")
        packages.remove_package(self.project, "Umbraco.Cms")
        self.assertEqual(self.text(), PROJECT.split("  <ItemGroup>")[0] + "</Project>\n")
        with self.assertRaises(ValueError):
            packages.remove_package(self.project, "Missing")

    def test_central_versions_are_changed_in_directory_packages_props(self):
        props = self.root / "Directory.Packages.props"
        props.write_text('<Project>\n  <PropertyGroup>\n    <ManagePackageVersionsCentrally>true</ManagePackageVersionsCentrally>\n  </PropertyGroup>\n'
                         '  <ItemGroup>\n    <PackageVersion Include="Example" Version="1.0.0" />\n  </ItemGroup>\n</Project>\n')
        self.project.write_text('<Project Sdk="Microsoft.NET.Sdk.Web">\n  <ItemGroup>\n    <PackageReference Include="Example" />\n  </ItemGroup>\n</Project>\n')
        packages.set_package(self.project, "Example", "2.0.0")
        packages.set_package(self.project, "New", "3.0.0")
        self.assertIn('<PackageVersion Include="Example" Version="2.0.0" />\n    <PackageVersion Include="New" Version="3.0.0" />', self.text(props))
        self.assertIn('<PackageReference Include="Example" />\n    <PackageReference Include="New" />', self.text())

    def test_names_and_versions_are_checked(self):
        for name, version in (("bad name", "1.0"), ("Example", "1.0\"/><Import Project=\"x"), ("../x", "1.0")):
            with self.subTest(name=name, version=version), self.assertRaises(ValueError):
                packages.set_package(self.project, name, version)
        self.assertEqual(self.text(), PROJECT)

    def test_the_admin_never_runs_dotnet_on_a_project_as_root(self):
        """dotnet add/remove and dotnet outdated read the project with MSBuild, which can run code"""
        source = (ROOT_DIR / "admin/app.py").read_text()
        package = source[source.index('    if kind == "dotnet_package":'):source.index('    if kind == "create_prod":')]
        self.assertNotIn('"dotnet", "add"', package)
        self.assertNotIn('"dotnet", "remove"', package)
        self.assertNotIn('"outdated", "--upgrade"', source)
        tools = (ROOT_DIR / "harbor/sites/tools.py").read_text()
        self.assertNotIn('"dotnet", "outdated"', tools)


if __name__ == "__main__":
    unittest.main()
