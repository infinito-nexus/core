# frozen_string_literal: true

require "json"
require "logger"
require "minitest/autorun"
require "stringio"

module Puma
  class Server
  end

  class ErrorLogger
    def title(options = {})
      format('%<text>s ("GET %<target>s" - (%<client>s)): %<error>s', options)
    end
  end
end

LOG_LIMITS = File.expand_path(
  "../../../../../../roles/web-app-gitlab/files/ruby/log_limits.rb",
  __dir__
)
require LOG_LIMITS

class LogLimitsTest < Minitest::Test
  DOCKER_LINE = 16_384
  ADDRESS = "203.0.113.7"

  # @param entry [String, Hash] what GitLab hands its logger, a Hash as one JSON line
  # @return [Array<String>] the lines gitlab-logger writes to the container log
  def container_lines(entry)
    file = StringIO.new
    logger = Logger.new(file)
    logger.formatter = ->(_severity, _time, _program, message) { "#{message}\n" }
    logger.info(entry.is_a?(Hash) ? JSON.generate(entry) : entry)
    file.string.each_line(chomp: true).reject(&:empty?).map { |line| forward(line) }
  end

  # @param line [String] one line of a log file below /var/log/gitlab
  # @return [String] the line as gitlab-logger forwards it: JSON stays JSON, text becomes a message
  def forward(line)
    fields = begin
      JSON.parse(line)
    rescue JSON::ParserError
      { "message" => line }
    end
    JSON.generate(fields).gsub(/[<>&\u2028\u2029]/) { |sign| format("\\u%04x", sign.ord) }
  end

  def refused(name)
    { "severity" => "INFO", "message" => "Failed Login: username=#{name} ip=#{ADDRESS}", "meta.remote_ip" => ADDRESS }
  end

  def test_a_refused_sign_in_reaches_the_log_unchanged
    line = container_lines(refused("mara.stein"))

    assert_equal [refused("mara.stein")], line.map { |text| JSON.parse(text) }
  end

  def test_no_user_name_makes_the_line_too_long_or_hides_the_address
    ["a" * 20_000, "<" * 11_000, "\u0001" * 11_000, "\u200b" * 11_000, "\u{1f600}" * 5_000].each do |name|
      lines = container_lines(refused(name))

      assert_equal 1, lines.size
      assert_operator lines.first.bytesize, :<, DOCKER_LINE
      message = JSON.parse(lines.first)["message"]
      assert_match(/\AFailed Login: username=#{Regexp.escape(name[0, 20])}/, message)
      assert message.end_with?(" ip=#{ADDRESS}")
    end
  end

  def test_blanks_around_the_name_do_not_hide_the_account
    ["\v", " ", "\u0000", "\u00a0", "\u2028"].each do |blank|
      entry = { "message" => "JWT authentication failed", "http_user" => "#{blank * 1_300}mara.stein#{blank * 1_300}",
                "service" => "<" * 5_000, "remote_ip" => ADDRESS }

      fields = JSON.parse(container_lines(entry).first)

      assert_equal [" mara.stein ", ADDRESS], fields.values_at("http_user", "remote_ip")
    end
  end

  def test_an_unusual_entry_does_not_stop_the_log
    lines = container_lines('{"duration":1e999,"path":"/search?q=plain-query"}')

    assert_equal ['{"duration":Infinity,"path":"/search"}'], lines.map { |line| JSON.parse(line)["message"] }
    file = StringIO.new
    [nil, :started].each { |entry| Logger.new(file) << entry }
    assert_equal "started", file.string
  end

  def test_a_request_full_of_long_fields_stays_one_short_line
    request = {
      "path" => "/#{'<' * 8_000}", "ua" => "&" * 8_000, "remote_ip" => "192.0.2.66, " * 600,
      "meta.remote_ip" => ADDRESS, "exception.backtrace" => ["app/models/user.rb:1"] * 900, "status" => 401
    }

    lines = container_lines(request)

    assert_equal 1, lines.size
    assert_operator lines.first.bytesize, :<, DOCKER_LINE
    assert_equal [ADDRESS, 401], JSON.parse(lines.first).values_at("meta.remote_ip", "status")
  end

  def test_many_long_fields_stay_one_short_line_with_their_ends
    request = (1..14).to_h { |number| ["field#{number}", "#{'<' * 5_000} ip=#{ADDRESS}"] }

    lines = container_lines(request)

    assert_equal 1, lines.size
    assert_operator lines.first.bytesize, :<, DOCKER_LINE
    assert(JSON.parse(lines.first).values.all? { |value| value.end_with?(" ip=#{ADDRESS}") })
  end

  def test_an_entry_too_long_by_its_field_names_stays_one_short_line
    [(1..3_000).to_h { |number| ["field#{number}", number] }, { "<" * 9_000 => 1 }].each do |entry|
      lines = container_lines(entry)

      assert_equal 1, lines.size
      assert_operator lines.first.bytesize, :<, DOCKER_LINE
    end
  end

  def test_the_query_of_a_request_is_not_logged
    request = {
      "path" => "/search?q=plain-query", "fullpath" => "/users/sign_in?q=plain-query&x=/../", "status" => 302,
      "location" => "https://git.example.test/users/sign_in?next=plain-query",
      "params" => [{ "key" => "q", "value" => "plain-query" }],
      "query_string" => "{project(fullPath:\"plain-query\"){id}}", "variables" => "{\"id\"=>\"plain-query\"}",
      "graphql" => [{ "operation_name" => "project", "variables" => "{\"id\"=>\"plain-query\"}" }]
    }

    line = container_lines(request).first

    refute_includes line, "plain-query"
    assert_equal(
      {
        "path" => "/search", "fullpath" => "/users/sign_in", "status" => 302,
        "location" => "https://git.example.test/users/sign_in", "graphql" => [{ "operation_name" => "project" }]
      },
      JSON.parse(line)
    )
  end

  def test_the_query_of_an_address_quoted_in_a_text_is_not_logged
    {
      'bad URI (is not URI?): "/search?q=plain-query"' => 'bad URI (is not URI?): "/search"',
      "Redirected to https://git.example.test/a?next=plain-query, then stopped" =>
        "Redirected to https://git.example.test/a, then stopped",
      "(see /help?topic='plain-query')." => "(see /help')."
    }.each do |text, expected|
      logged = [{ "message" => text }, text, { "exception.message" => [text] }].map do |entry|
        JSON.parse(container_lines(entry).first).values.flatten
      end

      assert_equal [[expected]] * 3, logged
    end
  end

  def test_a_question_mark_without_an_address_loses_nothing
    ["/projects is this broken? yes", "app/models/user.rb:3:in `admin?'", "SELECT 1 WHERE a = ? AND b = ?",
     "Is /search?, or /help? the page"].each do |text|
      logged = [{ "message" => text }, text].map { |entry| JSON.parse(container_lines(entry).first)["message"] }

      assert_equal [text, text], logged
    end
  end

  def test_half_a_sign_in_an_entry_does_not_stop_the_log
    entry = '{"message":"Failed Login: username=\\udc00 ip=203.0.113.7","\\udfff":["/a\\udc00?q=plain-query"]}'

    fields = JSON.parse(container_lines(entry).first)

    assert_equal "Failed Login: username=\ufffd ip=#{ADDRESS}", fields["message"].squeeze("\ufffd")
    assert_equal ["/a\ufffd"], fields.values.last.map { |text| text.squeeze("\ufffd") }
  end

  def test_a_puma_without_the_method_that_is_extended_stops_the_start
    puma = Puma.send(:remove_const, :ErrorLogger)
    Puma.const_set(:ErrorLogger, Class.new)

    error = assert_raises(NameError) { load(LOG_LIMITS, true) }

    assert_equal :title, error.name
  ensure
    Puma.send(:remove_const, :ErrorLogger)
    Puma.const_set(:ErrorLogger, puma)
  end

  def test_a_token_in_the_path_is_not_logged
    ["/-/invites/%s", "/-/invites/%s/accept", "/-/sent_notifications/%s/unsubscribe",
     "/-/namespace/7/sent_notifications/%s/unsubscribe"].each do |path|
      line = container_lines("path" => format(path, "plain-token"), "status" => 200).first

      assert_equal format(path, "[FILTERED]"), JSON.parse(line)["path"]
      quoted = container_lines("No route \"#{format(path, 'plain-token')}\" here").first
      assert_equal "No route \"#{format(path, '[FILTERED]')}\" here", JSON.parse(quoted)["message"]
    end
  end

  def test_a_line_break_in_a_text_entry_forges_no_entry_of_gitlab
    forged = JSON.generate(refused("root"))

    lines = container_lines("\nArgumentError (a\n#{forged}\n  #{forged}\nb):\n")

    messages = lines.map { |line| JSON.parse(line) }
    assert_equal [["message"]], messages.map(&:keys).uniq
    refute(messages.any? { |fields| fields["message"].start_with?("Failed Login") })
  end

  def test_a_long_text_line_is_cut_and_a_stack_trace_stays
    trace = (1..120).map { |number| "app/models/user.rb:#{number}:in `call'" }

    lines = container_lines("RuntimeError (#{'"' * 12_000}):\n#{trace.join("\n")}")

    assert_equal 121, lines.size
    assert_operator lines.map(&:bytesize).max, :<, DOCKER_LINE
    assert_equal trace, lines.drop(1).map { |line| JSON.parse(line)["message"] }
  end

  def test_a_broken_request_is_reported_by_puma_without_its_query
    title = Puma::ErrorLogger.new.title(
      text: "HTTP parse error, malformed request", client: "-", error: "#<Puma::HttpParserError: too long>",
      target: "/#{'<' * 8_000}?q=plain-query\" - (#{'<' * 9_000}".b
    )

    line = forward(title)

    assert_operator line.bytesize, :<, DOCKER_LINE
    refute_includes line, "plain-query"
    message = JSON.parse(line)["message"]
    assert message.start_with?("HTTP parse error, malformed request (\"GET /<<<")
    assert message.end_with?("#<Puma::HttpParserError: too long>")
  end

  def test_bytes_that_are_no_text_do_not_stop_the_log
    lines = container_lines("{\"path\":\"#{"\xFF" * 9_000}\"}".b)

    assert_equal 1, lines.size
    assert_operator lines.first.bytesize, :<, DOCKER_LINE
  end
end
