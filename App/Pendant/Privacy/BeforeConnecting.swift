import PendantKit
import SwiftUI

extension View {
    /// Says what the pendant records before the first one is connected, and connects after a yes.
    func explainsRecordingFirst() -> some View { modifier(BeforeConnecting()) }
}

private struct BeforeConnecting: ViewModifier {
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        @Bindable var model = model
        // The system's own sheet for a new pendant can't open until this one is gone.
        content.sheet(isPresented: $model.isExplainingRecording, onDismiss: model.connectIfAgreed) { WhatIsRecorded() }
    }
}

private struct WhatIsRecorded: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Fact("It records the people around you", systemImage: "waveform") {
                        Text("The pendant records all speech near it, not only yours. This app doesn't tell the people it records.")
                    }
                    Fact("Recordings move to this iPhone", systemImage: "iphone") {
                        Text("They're then cleared from the pendant. If this iPhone is backed up to iCloud, they're in that backup too.")
                        Text("If you connect a server you run, they're also backed up and transcribed there.")
                    }
                    Fact("Asking people is up to you", systemImage: "person.2") {
                        Text("In many places, everyone in a conversation has to agree before you record it.")
                    }
                }
            }
            .navigationTitle("Before you connect")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                Button {
                    model.agreeToRecord()
                    dismiss()
                } label: {
                    Text("Agree and connect").fontWeight(.semibold).frame(maxWidth: .infinity)
                }
                .filledButton()
                .controlSize(.large)
                .padding(.horizontal)
                .padding(.vertical, 12)
                .background(Color(.systemGroupedBackground))
            }
        }
        .presentationBackground(Color(.systemGroupedBackground))
    }
}

private struct Fact<Details: View>: View {
    let title: String
    let systemImage: String
    @ViewBuilder let details: Details

    init(_ title: String, systemImage: String, @ViewBuilder details: () -> Details) {
        self.title = title
        self.systemImage = systemImage
        self.details = details()
    }

    var body: some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline)
                VStack(alignment: .leading, spacing: 8) { details }.font(.subheadline)
            }
            .accessibilityElement(children: .combine)
        } icon: {
            PrivacyIcon(systemName: systemImage)
        }
        .padding(.vertical, 4)
    }
}
