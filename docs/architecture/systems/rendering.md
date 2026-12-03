# Map Rendering and Camera

The Macroquad adapter in `adapters/src/view/map/` reads the map through
`Map::dimensions`, `Map::terrain_at` and `Map::province_id_at`.
It owns camera, input and rendering state. Source files and methods
are indexed in the [code map](../implementation/code_map.md).

## Composition

`ViewGenerator::generate()` builds `MapTextureData` and `MapCamera`, then creates
a `GameScreen`. Texture creation requires an active Macroquad graphics context.
There are no `MapView` or `MapRenderer` types in the current implementation.

`MapTextureData::generate_from_world()` builds two images for texture upload:
geography uses biome colors, elevation lighting, random color variation and
province/map borders; elevation uses a continuous height color mapping. Textures
use nearest filtering, and the source images are dropped after upload.
Cosmetic color variation uses a separate random source from world generation.

`MapCamera` wraps a Macroquad `Camera2D`, initially framed to the map rectangle.
`begin()` selects it and `end()` restores the default camera.

## Frame loop and controls

`main_app` clears the background and calls `GameScreen::run()` each frame before
awaiting `next_frame()`. The screen updates camera/input, computes requested
pathfinding overlays and draws the selected texture and overlays.

| Input | Behavior |
| --- | --- |
| W/A/S/D | Pan, scaled by frame time and current zoom |
| Mouse wheel | Zoom in/out |
| 1 / keypad 1 | Geography texture |
| 2 / keypad 2 | Elevation texture |
| O | Toggle ore-deposit colors and legend |
| Left click | Select the last two map points and show their A* route in red |
| Right click | Show a Dijkstra reachable area with budget 1000 in purple |

Mouse positions are converted from screen to world coordinates and checked against
map texture bounds. The screen calls `World::path_between` for the route and
`World::reachable_from` for the reachable area, borrowing the pathfinder
sequentially. An unreachable A* query clears its previous path.


## Startup and frame sequence

```mermaid
sequenceDiagram
    participant App as main_app
    participant V as ViewGenerator
    participant G as GameScreen
    participant C as MapCamera
    participant W as World
    participant M as Macroquad
    App->>V: generate(world)
    V->>M: create textures in active graphics context
    V-->>App: GameScreen with textures and camera
    loop Each graphical frame
        App->>M: clear_background
        App->>G: run(world, pathfinder)
        G->>C: update camera and read input
        opt Valid map click
            G->>W: path_between or reachable_from
            W-->>G: path or reachable points
        end
        G->>C: begin world camera
        G->>M: draw selected texture and overlays
        G->>C: restore default camera
        App->>M: next_frame
    end
```

## Stored display mode

```mermaid
stateDiagram-v2
    [*] --> Geography
    Geography --> Eleavation: key 2 or keypad 2
    Eleavation --> Geography: key 1 or keypad 1
```

`Eleavation` is the current spelling of the Rust `CameraType` variant. These
states choose cached textures; switching mode does not regenerate terrain.
Hovering over a tile calls `World::inspect_tile` for its coastal and deposit
labels. The frame loop renders views of the current simulation state.
