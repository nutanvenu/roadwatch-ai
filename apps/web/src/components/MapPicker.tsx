import "leaflet/dist/leaflet.css";
import L from "leaflet";
import { MapContainer, Marker, TileLayer, useMapEvents } from "react-leaflet";

const pin = L.divIcon({
  className: "",
  html: '<div style="width:22px;height:22px;border-radius:50% 50% 50% 0;background:#1e40af;border:3px solid #fff;transform:rotate(-45deg);box-shadow:0 0 0 2px #1e40af"></div>',
  iconSize: [22, 22],
  iconAnchor: [11, 22],
});

export const DEFAULT_CENTER: [number, number] = [43.6532, -79.3832];

function ClickHandler({ onPick }: { onPick: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (event) => onPick(event.latlng.lat, event.latlng.lng) });
  return null;
}

export interface MapPickerProps {
  value: { latitude: number; longitude: number } | null;
  onChange: (lat: number, lng: number) => void;
  tileUrl: string;
  attribution: string;
}

export function MapPicker({ value, onChange, tileUrl, attribution }: MapPickerProps) {
  const center: [number, number] = value ? [value.latitude, value.longitude] : DEFAULT_CENTER;
  return (
    <div className="overflow-hidden rounded-md border border-slate-400">
      <MapContainer center={center} zoom={15} className="h-72 w-full" scrollWheelZoom={false}>
        <TileLayer url={tileUrl} attribution={attribution} />
        <ClickHandler onPick={onChange} />
        {value && <Marker position={[value.latitude, value.longitude]} icon={pin} />}
      </MapContainer>
    </div>
  );
}
