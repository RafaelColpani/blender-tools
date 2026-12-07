# Blender Tools

![Blender](https://img.shields.io/badge/Blender-5.2+-E87D0D?logo=blender&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)

A collection of Blender Python tools for Technical Art, asset preparation and game engine integration.

This repository contains tools designed to improve 3D workflows, automate repetitive tasks and simplify asset delivery between Blender and real-time engines.


## Tools

| Tool | Description | Status |
|---|---|---|
| [Unity Export](tools/unity-export/) | Prepare and export 3D assets from Blender to Unity using FBX. | In Development |
| [Unreal Export](tools/unreal-export/) | Prepare and export 3D assets from Blender to Unreal Engine. | Planned |
| [Material Translator](tools/material-translator/) | Extract Blender material properties and generate engine-specific configuration files. | Planned |

## Tools Description
<details>
<summary><strong>Unity Export</strong></summary>

A Blender tool for preparing and exporting assets to Unity.

<img src="docs\images\UnityExport.PNG" width="250">

**Features:**
- Export selected objects or collections.
- Center object pivots and normalize transforms.
- Apply rotation and scale.
- Configure FBX export settings.
- Define output directory and filename independently.
- Preserve original scene objects during export.

</details>

<details>
<summary><strong>Material Translator</strong></summary>

A tool for translating Blender material properties into engine-specific configurations.

**Planned features:**
- Extract Principled BSDF properties.
- Map Base Color, Roughness, Metallic, Alpha and Emission.
- Convert material parameters between engines.
- Generate JSON configuration files.
- Support Unity and Unreal Engine.

<img src="docs\images\MaterialTranslator.PNG" width="250">

</details>

## Project Structure

```text
blender-tools/
├── tools/
│   ├── unity-export/
│   ├── unreal-export/
│   └── material-translator/
│
├── docs/
│   └── images/
│
├── README.md
└── .gitignore
```

## Requirements

- Blender 5.2 or later.
- Python API included with Blender.
- Additional requirements will be documented individually when needed.


## References

- [Blender Python API](https://docs.blender.org/api/current/)
- [Blender Extensions Documentation](https://docs.blender.org/manual/en/latest/advanced/extensions/index.html)
- [Unity Manual](https://docs.unity3d.com/Manual/)
- [Unreal Engine Documentation](https://dev.epicgames.com/documentation/en-us/unreal-engine)


