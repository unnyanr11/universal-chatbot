# Visual chatbot builder

Open **Builder** in Assistant Studio. Create another assistant with **New chatbot**, or select one that already exists.

1. **Design**: choose a starting template, or enter the name, greeting, purpose, answer style, font, colour and suggested questions. The appearance preview updates without a server call. Paste website URLs to restrict allowed embedding domains. Save & continue commits a private draft, not a public version.
2. **Knowledge**: upload supported documents, enter text/FAQs directly, or approve extracted text from a public HTTPS page. Watch the ready, preparing and failed counts. Failed imports can be retried. “Teach” means indexing supplied information for retrieval, not training the language model weights.
3. **Try it**: create a real isolated preview session, which expires in ten minutes. It can answer using unpublished knowledge but cannot perform real booking, support or enquiry actions. Connecting a model provider is optional; source-based answers work without a model key.
4. **Publish**: inspect the ready sources and embedding domains, affirm the review, then publish. Publication is rejected if the expected ready source IDs no longer match the database. Existing revision checks also prevent overwriting another saved configuration. Failed sources are excluded and pending sources block publishing in the builder. Publication alone does not enable guest chat.
5. **Share**: explicitly enable and save public guest access. Choose a hosted link, WordPress plugin or website embed code. Advanced features such as verified appointments and signed identity are optional. Some website builders require a paid plan for custom code; the hosted link works independently of their code injection features.

The existing Settings, Knowledge, Integrate and Setup guide remain available for advanced management. Saved drafts and uploaded sources remain in the server workspace when revisiting the builder; the current step is stored in the browser session; unsaved editing state is not persisted across page reloads. Platform guidance is not a native marketplace app or mobile SDK.

The builder is loaded only when opened, uses the existing configuration, retrieval, preview and publication APIs, and keeps publication and guest access separate. It does not store provider keys or preview credentials in browser persistence.
