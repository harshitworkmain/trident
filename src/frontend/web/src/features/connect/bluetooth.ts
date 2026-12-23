/**
 * Live readings over standard Bluetooth health services, through Web Bluetooth: any watch, band, chest strap
 * or oximeter that shares them works, whatever its make. Vendor-private protocols are not used.
 */

export type Reading =
  | { type: 'heart_rate'; value: number; contact?: boolean }
  | { type: 'rr_interval'; values: number[] }
  | { type: 'spo2'; value: number }
  | { type: 'battery'; value: number };

export interface DeviceInfo { vendor?: string; model?: string }
export type LinkState = 'connecting' | 'live' | 'reconnecting';

// The parts of Web Bluetooth used here; TypeScript's DOM library does not include it.
interface Characteristic extends EventTarget {
  value?: DataView;
  readValue(): Promise<DataView>;
  startNotifications(): Promise<Characteristic>;
}
interface Service { getCharacteristic(id: number): Promise<Characteristic> }
interface Gatt { connected: boolean; connect(): Promise<Gatt>; disconnect(): void; getPrimaryService(id: number): Promise<Service> }
interface BtDevice extends EventTarget { name?: string; gatt?: Gatt }
interface Bluetooth { requestDevice(o: unknown): Promise<BtDevice> }

const HEART_RATE = 0x180d;
const OXIMETER = 0x1822;
const BATTERY = 0x180f;
const DEVICE_INFO = 0x180a;

const bluetooth = () => (navigator as Navigator & { bluetooth?: Bluetooth }).bluetooth;
export const hasBluetooth = () => !!bluetooth();

/** Heart Rate Measurement (0x2A37): rate, skin contact where the sensor reports it, and beat intervals. */
export function parseHeartRate(d: DataView): Reading[] {
  const flags = d.getUint8(0);
  let i = 1;
  let bpm: number;
  if (flags & 1) { bpm = d.getUint16(i, true); i += 2; } else { bpm = d.getUint8(i); i += 1; }
  if (flags & 8) i += 2; // energy expended
  const out: Reading[] = [{ type: 'heart_rate', value: bpm, ...(flags & 4 ? { contact: !!(flags & 2) } : {}) }];
  const rr: number[] = [];
  if (flags & 16) for (; i + 1 < d.byteLength; i += 2) rr.push(Math.round((d.getUint16(i, true) * 1000) / 1024));
  if (rr.length) out.push({ type: 'rr_interval', values: rr });
  return out;
}

/** IEEE 11073 16-bit float: 4-bit exponent, 12-bit mantissa. Null for its special "no value" codes. */
function sfloat(raw: number): number | null {
  let m = raw & 0x0fff;
  let e = raw >> 12;
  if (m >= 0x07fe && m <= 0x0802) return null;
  if (m >= 0x0800) m -= 0x1000;
  if (e >= 8) e -= 16;
  return m * 10 ** e;
}

/** PLX Continuous Measurement (0x2A5F). Demo, test, calibrating, unavailable or invalid values are left out. */
export function parseOximeter(d: DataView): Reading[] {
  const flags = d.getUint8(0);
  const status = 5 + (flags & 1 ? 4 : 0) + (flags & 2 ? 4 : 0);
  if (flags & 4 && d.getUint16(status, true) & 0b1011_1100_0000_0000) return [];
  const spo2 = sfloat(d.getUint16(1, true));
  const pulse = sfloat(d.getUint16(3, true));
  const out: Reading[] = [];
  if (spo2 !== null) out.push({ type: 'spo2', value: spo2 });
  if (pulse !== null) out.push({ type: 'heart_rate', value: pulse });
  return out;
}

export class SensorLink {
  private closed = false;

  private constructor(private device: BtDevice, private onReading: (r: Reading) => void,
    private onState: (s: LinkState) => void) {}

  get name() { return this.device.name || 'Bluetooth device'; }

  /** Opens the browser's device chooser; must be called from a tap. `all` lists devices that do not
   *  advertise a health service (some watches only reveal it after connecting). */
  static async choose(all: boolean, onReading: (r: Reading) => void, onState: (s: LinkState) => void) {
    const optionalServices = [HEART_RATE, OXIMETER, BATTERY, DEVICE_INFO];
    const device = await bluetooth()!.requestDevice(all ? { acceptAllDevices: true, optionalServices }
      : { filters: [{ services: [HEART_RATE] }, { services: [OXIMETER] }], optionalServices });
    return new SensorLink(device, onReading, onState);
  }

  /** Connects and keeps reconnecting until `close`. Throws only when the first connection fails. */
  async open(): Promise<DeviceInfo> {
    this.onState('connecting');
    try {
      const info = await this.connect();
      this.device.addEventListener('gattserverdisconnected', this.onDrop);
      // the device may have dropped between the last answer and the listener
      if (!this.device.gatt?.connected) void this.onDrop();
      return info;
    } catch (e) {
      this.close();
      throw e;
    }
  }

  close() {
    this.closed = true;
    this.device.removeEventListener('gattserverdisconnected', this.onDrop);
    this.device.gatt?.disconnect();
  }

  private onDrop = async () => {
    for (let wait = 1000; !this.closed; wait = Math.min(wait * 2, 30_000)) {
      this.onState('reconnecting');
      await new Promise((r) => { setTimeout(r, wait); });
      if (this.closed) return;
      try { await this.connect(); return; } catch { /* out of range: try again */ }
    }
  };

  private async connect(): Promise<DeviceInfo> {
    const gatt = await this.device.gatt!.connect();
    const subscribe = async (service: number, characteristic: number, parse: (d: DataView) => Reading[]) => {
      try {
        const c = await (await gatt.getPrimaryService(service)).getCharacteristic(characteristic);
        c.addEventListener('characteristicvaluechanged', () => {
          try { if (c.value && !this.closed) parse(c.value).forEach(this.onReading); } catch { /* a malformed packet */ }
        });
        await c.startNotifications();
        return true;
      } catch { return false; }
    };
    const heart = await subscribe(HEART_RATE, 0x2a37, parseHeartRate);
    const oxygen = await subscribe(OXIMETER, 0x2a5f, parseOximeter);
    if (this.closed) { gatt.disconnect(); return {}; }
    if (!heart && !oxygen) {
      gatt.disconnect();
      throw new Error('no-health-service');
    }
    this.onState('live');
    const battery = (d: DataView): Reading[] => [{ type: 'battery', value: d.getUint8(0) }];
    await subscribe(BATTERY, 0x2a19, battery);
    const read = async (service: number, characteristic: number) => {
      try { return await (await (await gatt.getPrimaryService(service)).getCharacteristic(characteristic)).readValue(); } catch { return null; }
    };
    const level = await read(BATTERY, 0x2a19);
    if (level?.byteLength) battery(level).forEach(this.onReading);
    const text = (d: DataView | null) => (d ? new TextDecoder().decode(d).replace(/\0/g, '').trim() || undefined : undefined);
    return { vendor: text(await read(DEVICE_INFO, 0x2a29)), model: text(await read(DEVICE_INFO, 0x2a24)) };
  }
}
