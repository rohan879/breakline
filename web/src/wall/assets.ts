import type { DataSource } from "../datasource";
import { parseBuildingsGeoJson, type BuildingFeature } from "./buildingStatus";

export interface SiteAssets {
  basemap: CanvasImageSource;
  buildings: BuildingFeature[];
}

export async function loadBuildings(url: string): Promise<BuildingFeature[]> {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(
      `GET ${url} failed: ${response.status} ${response.statusText}`,
    );
  }
  return parseBuildingsGeoJson(await response.json());
}

export async function loadBasemap(url: string): Promise<CanvasImageSource> {
  const image = new Image();
  image.src = url;
  await image.decode();
  return image;
}

export async function loadSiteAssets(
  source: DataSource,
  siteId: string,
): Promise<SiteAssets> {
  const [basemap, buildings] = await Promise.all([
    loadBasemap(source.assetUrl(siteId, "basemap.png")),
    loadBuildings(source.assetUrl(siteId, "buildings.geojson")),
  ]);
  return { basemap, buildings };
}
