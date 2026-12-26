import AVFoundation
import ServerKit
import SwiftUI
import VisionKit

/// Reads the server's QR code with the camera.
struct PairingScanner: View {
    let onScan: (PairingLink) -> Void

    private enum Camera {
        case asking, ready, notAllowed, unsupported
    }

    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @State private var camera = Camera.asking
    @State private var problem: String?

    var body: some View {
        NavigationStack {
            content
                .navigationTitle("Scan QR code")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                }
        }
        .task {
            guard DataScannerViewController.isSupported else {
                camera = .unsupported
                return
            }
            let isAllowed = await AVCaptureDevice.requestAccess(for: .video)
            camera = isAllowed && DataScannerViewController.isAvailable ? .ready : .notAllowed
        }
        .onChange(of: scenePhase) {
            // Someone who leaves may come back through a link, whose own sheet can't open over this one.
            if scenePhase == .background { dismiss() }
        }
    }

    @ViewBuilder private var content: some View {
        switch camera {
        case .asking:
            Color.clear
        case .ready:
            CodeScanner { text in
                do {
                    onScan(try PairingLink(text))
                    dismiss()
                } catch {
                    problem = error.localizedDescription
                }
            }
            .ignoresSafeArea(edges: .bottom)
            .overlay(alignment: .bottom) {
                Text(problem ?? "Point the camera at the QR code from your server.")
                    .font(.subheadline)
                    .multilineTextAlignment(.center)
                    .padding()
                    .background(.regularMaterial, in: .rect(cornerRadius: 12))
                    .padding()
            }
        case .notAllowed:
            ContentUnavailableView {
                Label("Camera access is off", systemImage: "camera")
            } description: {
                Text("Allow the camera for Wordfob in Settings, or type the address and code.")
            } actions: {
                Link("Open Settings", destination: URL(string: UIApplication.openSettingsURLString)!).fontWeight(.semibold)
            }
        case .unsupported:
            ContentUnavailableView(
                "This iPhone can't scan codes", systemImage: "qrcode.viewfinder", description: Text("Type the address and code.")
            )
        }
    }
}

private struct CodeScanner: UIViewControllerRepresentable {
    let onText: (String) -> Void

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])], isHighlightingEnabled: true)
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(_ scanner: DataScannerViewController, context: Context) {
        context.coordinator.onText = onText
        // Throws only when the camera is unavailable, which is checked before this view is shown.
        if !scanner.isScanning { try? scanner.startScanning() }
    }

    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator: Coordinator) {
        scanner.stopScanning()
    }

    @MainActor
    final class Coordinator: DataScannerViewControllerDelegate {
        var onText: (String) -> Void = { _ in }

        func dataScanner(_ dataScanner: DataScannerViewController, didAdd addedItems: [RecognizedItem], allItems: [RecognizedItem]) {
            for case .barcode(let code) in addedItems {
                if let text = code.payloadStringValue { return onText(text) }
            }
        }
    }
}
