    func testTakesPictures() async throws {
        let server = try await StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        let recording = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        app.goBack()
        let question = "What did I want to do about my teeth?"
        server.answer("GET /v1/search") { Examples.search($0, found: recording, example: "search-by-meaning", for: question) }
        server.answer("POST /v1/ask") { .json("200 OK", Examples.answer(to: $0, from: recording)) }
        let largest = ProcessInfo.processInfo.environment["LARGEST"] != nil
        if largest {
            app.terminate()
            app.launchArguments = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
            app.launch()
        }
        func take(_ name: String) async throws {
            try await Task.sleep(for: .seconds(1))
            app.attachScreenshot(to: self, named: name)
            guard largest else { return }
            app.swipeUp()
            try await Task.sleep(for: .seconds(1))
            app.attachScreenshot(to: self, named: name + ", further down")
            app.swipeDown()
            app.swipeDown()
        }
        func reach(_ element: XCUIElement) {
            _ = element.waitForExistence(timeout: 5)
            for _ in 0..<8 where !(element.exists && element.isHittable) { app.swipeUp(velocity: .slow) }
        }
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText(question)
        try await Task.sleep(for: .seconds(2))
        app.attachScreenshot(to: self, named: "1 Typing")
        field.typeText("\n")
        try await take("2 Search")
        let ask = app.buttons["Ask “\(question)”"]
        guard ask.waitForExistence(timeout: 2) else {
            // The app before this change: what Search looks like after going back from a recording.
            guard !largest else { return }
            app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch.tap()
            XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
            app.goBack()
            try await Task.sleep(for: .seconds(2))
            app.attachScreenshot(to: self, named: "3 Back from a recording")
            return
        }

        server.hold("POST /v1/ask")
        ask.tap()
        try await take("3 Asking")
        server.release()
        reach(app.staticTexts["You wanted to call the dentist."])
        try await take("4 Answer")
        let moment = app.buttons.matching(NSPredicate(format: "label CONTAINS 'At 0:08' AND label CONTAINS 'call the dentist'")).firstMatch
        reach(moment)
        moment.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        app.buttons["Pause"].tap()
        try await Task.sleep(for: .seconds(1))
        app.attachScreenshot(to: self, named: "5 Playing")
        app.goBack()
        app.goBack()

        for (name, status, example) in [("6 No answer", "200 OK", "ask-nothing-found"), ("7 Model off", "424 Failed Dependency", "error-model-away"), ("8 No model", "424 Failed Dependency", "error-no-model")] {
            server.answer("POST /v1/ask") { _ in .json(status, Examples.data(example)) }
            reach(ask)
            ask.tap()
            try await take(name)
            app.goBack()
        }
        server.answer("POST /v1/ask") { request in
            var answer = try! JSONSerialization.jsonObject(with: Examples.answer(to: request, from: recording)) as! [String: Any]
            let first = (answer["claims"] as! [[String: Any]])[0]
            var second = first, citation = (first["citations"] as! [[String: Any]])[0]
            var elsewhere = citation["recording"] as! [String: Any]
            elsewhere["first_page"] = 99_999
            citation["recording"] = elsewhere
            second["text"] = "You also wanted to buy coffee, and to send the project notes on Friday."
            second["citations"] = [(first["citations"] as! [[String: Any]])[0], citation]
            answer["claims"] = [first, second]
            return .json("200 OK", try! JSONSerialization.data(withJSONObject: answer))
        }
        reach(ask)
        ask.tap()
        try await take("9 Two parts")
    }

