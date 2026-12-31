# frozen_string_literal: true

require "logger"
require "minitest/autorun"
require "stringio"

class DiscourseLogToStderrTest < Minitest::Test
  SCRIPT = File.expand_path(
    "../../../../../../../roles/web-app-discourse/files/ruby/initializers/log_to_stderr.rb",
    __dir__
  )

  DOCKER_SPLITS_AFTER_BYTES = 16 * 1024

  class FileLogger < ::Logger; end

  Pattern = Struct.new(:text)

  Message = Struct.new(:severity, :progname, :message) do
    def =~(pattern)
      pattern.is_a?(Pattern) ? message.include?(pattern.text) : message =~ pattern
    end
  end

  class Store
    attr_accessor :ignore, :error
    attr_reader :reports

    def initialize = @reports = []

    def kept = reports.map { |report| report[2] }

    def report(severity, progname, message, opts = {})
      raise error if error

      @reports << [severity, progname, message, opts]
      "record #{@reports.size}"
    end
  end

  class LogsterLogger < ::Logger
    attr_reader :store

    def initialize(stderr)
      super(nil, level: ::Logger::INFO)
      @store = Store.new
      @stderr = stderr
    end

    def add(severity, message = nil, progname = nil)
      return true if severity < level

      message, progname = progname, nil if message.nil?
      store.report(severity, progname, message, {})
    rescue StandardError => e
      @stderr.puts "Failed to report error: #{e} #{message}"
    end
  end

  class BroadcastLogger
    attr_reader :broadcasts

    def initialize(*loggers) = @broadcasts = loggers

    def stop_broadcasting_to(logger) = @broadcasts.delete(logger)

    def info(message) = @broadcasts.each { |logger| logger.info(message) }

    def warn(message) = @broadcasts.each { |logger| logger.warn(message) }

    def error(message) = @broadcasts.each { |logger| logger.error(message) }
  end

  Holder = Struct.new(:logger)
  Setting = Struct.new(:skip_redis) do
    def skip_redis? = skip_redis
  end

  def setup
    @log_file = StringIO.new
    @container_log = StringIO.new
    @logster = LogsterLogger.new(@container_log)
    @rails = BroadcastLogger.new(FileLogger.new(@log_file), @logster)
  end

  # @param skip_redis [Boolean] whether Discourse runs without Redis, as in an asset build
  def boot(skip_redis: false)
    logger = @logster
    logster = Module.new
    logster.const_set(:Message, Message)
    logster.define_singleton_method(:logger) { logger }

    discourse = Module.new
    discourse.const_set(:STDERR, @container_log)
    discourse.const_set(:GlobalSetting, Setting.new(skip_redis))
    discourse.const_set(:Rails, Holder.new(@rails))
    discourse.const_set(:Logster, logster)
    discourse.const_set(:ActiveSupport, Module.new { const_set(:Logger, FileLogger) })
    discourse.module_eval(File.read(SCRIPT), SCRIPT)
  end

  def test_warnings_and_exceptions_reach_the_container_log_once
    boot
    @rails.warn("(oidc) Authentication failure!")
    @logster.add(Logger::FATAL, "PG::ConnectionBad (server closed)", "web-exception")

    assert_equal(
      [
        ["WARN", ": (oidc) Authentication failure!"],
        ["FATAL", "web-exception: PG::ConnectionBad (server closed)"],
      ],
      @container_log.string.scan(/(WARN|FATAL) -- (.*)/)
    )
  end

  def test_a_record_handed_straight_to_the_store_reaches_the_container_log
    boot
    @logster.store.report(Logger::WARN, "discourse", "mail is not delivered", env: {})

    assert_includes @container_log.string, "WARN -- discourse: mail is not delivered\n"
  end

  def test_logster_gets_each_record_as_it_was_sent
    boot
    answer = @logster.store.report(Logger::ERROR, "discourse", "first\nsecond", env: { "job" => "mail" })

    assert_equal "record 1", answer
    assert_equal [[Logger::ERROR, "discourse", "first\nsecond", { env: { "job" => "mail" } }]], @logster.store.reports
  end

  def test_the_request_lines_of_rails_stay_out_of_the_container_log
    boot
    @rails.info('Started GET "/search?q=private"')

    assert_empty @container_log.string
  end

  def test_nothing_is_written_to_the_log_file_as_well
    boot
    @rails.warn("(oidc) Authentication failure!")

    assert_empty @log_file.string
  end

  def test_a_process_without_redis_keeps_its_log_file
    boot(skip_redis: true)
    @rails.warn("(oidc) Authentication failure!")

    assert_includes @log_file.string, "(oidc) Authentication failure!"
    assert_equal ["(oidc) Authentication failure!"], @logster.store.kept
    assert_empty @container_log.string
  end

  def test_a_record_the_store_ignores_stays_out_of_the_container_log
    @logster.store.ignore = [/^RoutingError \(No route/, Pattern.new("PLANTED token")]
    boot
    @rails.error('RoutingError (No route matches [GET] "/chat/hooks/PLANTED")')
    @rails.error("a PLANTED token")
    @rails.error("NoMethodError (undefined method)")

    assert_equal ["NoMethodError (undefined method)"], @container_log.string.scan(/-- : (.*)/).flatten
  end

  def test_a_record_is_one_line_whatever_a_visitor_sends
    {
      "a\nb\r\nc" => "a b  c",
      "a\u0085b\u2028c\u2029d" => "a b c d",
      "a\e[31mb\u0000c\td" => "a [31mb c d",
      "a\xFF\nb" => "a\uFFFD b",
      "a\xFF\nb".b => "a\uFFFD b",
    }.each do |sent, logged|
      setup
      boot
      @rails.error(sent)

      assert_match(/\AE, .* ERROR -- : #{Regexp.escape(logged)}\n\z/, @container_log.string.dup.force_encoding("UTF-8"))
    end
  end

  def test_an_exception_object_is_one_line
    boot
    @rails.error(ArgumentError.new("a\nb"))

    assert_equal 1, @container_log.string.lines.size
    assert_includes @container_log.string, "ArgumentError"
  end

  def test_a_large_message_is_cut_for_the_container_log_only
    boot
    @rails.error("L" * 3_000_000)

    assert_equal 4000, @container_log.string.count("L")
    assert_equal 3_000_000, @logster.store.kept.first.size
  end

  def test_the_longest_line_fits_into_one_journal_entry
    boot
    @logster.add(Logger::FATAL, "\u{1F512}" * 5000, "web-exception")

    assert_operator @container_log.string.bytesize, :<, DOCKER_SPLITS_AFTER_BYTES
  end

  def test_a_warning_that_holds_private_data_stays_in_logster
    records = [
      "OIDC Log: Loaded JWT\n\nsub: PLANTED",
      "OIDC Debugging: request POST https://id.example/token\n\nclient_secret=PLANTED",
      "OAuth Debugging: request POST https://oauth2.example/token\n\nclient_secret=PLANTED",
      "OAuth2 Debugging: request GET https://oauth2.example/me\n\nBearer PLANTED",
      "Verbose SSO log: Started SSO process\n\nnonce: PLANTED",
      "Failed to create BrowserPageviewEvent with payload {url: \"https://forum.example/?q=PLANTED\"}: server closed",
      "Debugging chat webhook payload for endpoint PLANTED: {\"text\":\"hello\"}",
      "Email can not be processed: BadDestinationAddress\n\nTo: replies+PLANTED@forum.example",
    ]
    boot
    records.each { |record| @rails.warn(record) }

    assert_empty @container_log.string
    assert_equal records, @logster.store.kept
  end

  def test_an_error_of_openid_connect_reaches_the_container_log
    boot
    @rails.error("OIDC Log: request timed out")

    assert_includes @container_log.string, "ERROR -- : OIDC Log: request timed out"
  end

  def test_a_store_that_fails_adds_no_raw_text
    @logster.store.error = IOError.new("closed")
    boot
    @rails.error("first\nsecond")

    assert_equal(
      ["first second", "Logster stored no record: IOError"],
      @container_log.string.scan(/ ERROR -- : (.*)/).flatten
    )
    assert_equal 2, @container_log.string.lines.size
  end

  def test_a_discourse_without_a_log_file_stops_at_boot
    @rails = BroadcastLogger.new(@logster)

    assert_raises(IndexError) { boot }
  end
end
