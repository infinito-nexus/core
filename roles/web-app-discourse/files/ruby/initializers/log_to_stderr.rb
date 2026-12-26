# frozen_string_literal: true

unless GlobalSetting.skip_redis?
  Rails.logger.stop_broadcasting_to(
    Rails.logger.broadcasts.grep(ActiveSupport::Logger).fetch(0),
  )

  container_log = Logger.new(STDERR, level: Logger::WARN)
  private_warnings = [
    "OIDC Log: ",
    "OIDC Debugging: ",
    "OAuth Debugging: ",
    "OAuth2 Debugging: ",
    "Verbose SSO log: ",
    "Failed to create BrowserPageviewEvent with payload ",
    "Debugging chat webhook payload for endpoint ",
    "Email can not be processed: ",
  ]

  Logster.logger.store.singleton_class.prepend(
    Module.new do
      define_method(:report) do |severity, progname, message, opts = {}|
        text = message.is_a?(String) ? message : message.inspect
        text = String.new(text, encoding: Encoding::UTF_8).scrub[0, 4000]
        record = Logster::Message.new(severity, progname, text)
        held_back = severity == Logger::WARN && text.start_with?(*private_warnings)
        unless held_back || Array(ignore).any? { |pattern| record =~ pattern }
          container_log.add(severity, text.gsub(/[[:cntrl:]\u2028\u2029]/, " "), progname)
        end
        super(severity, progname, message, opts)
      rescue StandardError => error
        container_log.error("Logster stored no record: #{error.class}")
      end
    end,
  )
end
