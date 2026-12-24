# Pendant

An iPhone app that keeps a Limitless Pendant working without Limitless. It copies recordings off the pendant over Bluetooth, stores them on the phone and plays them back. It uses no server or account.

## Safety

The app cannot delete recordings, reset the pendant, change its firmware or turn on audio encryption. Those commands are not in the code (see `PendantCommand`), and a test checks what is sent.

The cost is that the pendant's storage never empties. It holds about 35 hours of audio and stops recording when full, and the pendant may resend old pages on every sync.

## Layout

- `App/Pendant`: the SwiftUI app.
- `PendantKit/Sources/PendantKit`: Bluetooth, protocol, sync and storage. Also builds for macOS.
- `PendantKit/Sources/PendantSimulator`: a simulated pendant. The iOS simulator has no Bluetooth, so the app uses this there.

Pages are stored exactly as the pendant sent them, in SQLite. Recordings are worked out from the pages each time.

## Test

```sh
swift test --package-path PendantKit
xcodebuild test -project Pendant.xcodeproj -scheme Pendant -destination 'platform=iOS Simulator,name=iPhone 17 Pro'
```

## Run on an iPhone

1. In Xcode > Settings > Accounts, add your Apple Account.
2. Open `Pendant.xcodeproj`. For the Pendant target, under Signing & Capabilities, choose your team. Change the bundle identifier if Xcode says it is taken.
3. Connect the iPhone and turn on Settings > Privacy & Security > Developer Mode.
4. Choose the iPhone as the destination and run.

With a free Apple Account the app stops opening after 7 days and has to be run from Xcode again.

The pendant pairs with one device at a time. If it is still paired to another one, the app says it didn't pair. Unplug it from USB before connecting: it may not be discoverable while charging.

### Moving a pendant from another phone

This worked on a real pendant with firmware 1.1.20 and left its stored pages in place:

1. Connect the pendant to a computer over USB and open its serial console at 115200 baud.
2. Type `ble unpair` and wait for `Unpaired BLE devices`. Type nothing else: the same console can erase the pendant.
3. On the iPhone, forget Pendant in Settings > Bluetooth if it is listed, then turn Bluetooth off and on.
4. Unplug the pendant and connect from the app.
