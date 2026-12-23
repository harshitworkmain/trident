/** How each kind of device reaches this page. Sources and dates: docs/ANY_WEARABLE.md. */
export interface DeviceGuide { name: string; route: 'live' | 'app' | 'delayed' | 'none'; how: string }

export const DEVICE_GUIDES: DeviceGuide[] = [
  { name: 'WHOOP', route: 'live', how: 'In the WHOOP app, open the device settings and turn on HR Broadcast. Then press “Connect by Bluetooth” above.' },
  { name: 'Fitbit Charge 6, Fitbit Air, Pixel Watch 2 or newer', route: 'live', how: 'Turn on heart-rate sharing on the tracker or watch. On a Charge 6, swipe down from the clock to find it. It shares with one device at a time, so disconnect gym equipment first.' },
  { name: 'Other Fitbits (Versa, Sense, Inspire, Charge 5)', route: 'delayed', how: 'These cannot share live. If “Fitbit without live sharing” is shown above, sign in with Google there. If it is not shown, the control room has not set it up.' },
  { name: 'Samsung Galaxy Watch', route: 'app', how: 'Samsung’s own software does not share heart rate with web pages. On a Galaxy Watch 4 or newer, install a watch app that broadcasts heart rate, such as “Heart for Bluetooth” from Google Play, start it, then press “Connect by Bluetooth”. It is made by another developer, and some watches stop it when their screen turns off.' },
  { name: 'Garmin, Polar, Coros, Amazfit, Huawei', route: 'live', how: 'Most models have a setting called Broadcast Heart Rate, HR Broadcast or HR Data Broadcasts. Turn it on, then press “Connect by Bluetooth”.' },
  { name: 'Chest straps and arm bands', route: 'live', how: 'Any strap with standard Bluetooth heart rate works. Wear it, wet the contacts if it asks for that, and connect. Straps that also send single beats give better data.' },
  { name: 'Fingertip oximeters', route: 'live', how: 'Works when the oximeter uses the standard Bluetooth Pulse Oximeter service. Many low-cost models only talk to their own app and will not appear.' },
  { name: 'Apple Watch', route: 'app', how: 'Apple does not let web pages read the watch. A third-party app that broadcasts heart rate over Bluetooth is needed, and this page must run in Chrome or Edge on an Android phone or a computer.' },
];
