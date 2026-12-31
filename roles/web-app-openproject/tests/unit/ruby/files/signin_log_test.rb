# frozen_string_literal: true

require "json"
require "logger"
require "minitest/autorun"
require "ostruct"

class SigninLogTest < Minitest::Test
  SCRIPT = File.expand_path(
    "../../../../../../roles/web-app-openproject/files/ruby/signin_log.rb",
    __dir__
  )
  OPENPROJECT = File.expand_path("../support/openproject.rb", __dir__)
  DOCKER_LINE_BYTES = 16_384
  ADDRESS = "203.0.113.9"
  SECRET = "guessed-secret"

  # @yieldparam openproject [Module] stand-ins of OpenProject and its libraries, before the initializer runs
  # @return [Module] the same stand-ins, after it ran
  def started
    openproject = Module.new
    load(OPENPROJECT, openproject)
    yield openproject if block_given?
    load(SCRIPT, openproject)
    openproject
  end

  # @yieldparam openproject [Module] the started stand-ins, see started
  # @return [Array(String)] lines the container log gets
  def log_of
    written, = capture_io { yield started }
    written.b.lines
  end

  # @param missing [String] what the message has to name
  # @yieldparam openproject [Module] the stand-ins, for the block to take something away from
  def assert_refuses_to_start(missing, &)
    error = nil
    capture_io { error = assert_raises(NameError, ArgumentError) { started(&) } }
    assert_includes error.message, missing
  end

  # @param credentials [String] user name, colon and password
  # @return [String] the Authorization header that carries them
  def basic(credentials)
    "Basic #{[credentials].pack('m0')}"
  end

  # @param authorization [String, nil] Authorization header
  # @return [Array(String)] lines a refused API request leaves
  def refused_api_request(authorization)
    log_of do |openproject|
      openproject::OpenProject::Authentication::Manager.refuse(
        "HTTP_AUTHORIZATION" => authorization, "REMOTE_ADDR" => ADDRESS
      )
    end
  end

  # @param params [Hash] parameters the visitor sent to the form
  # @param action [String, nil] action of the controller
  # @param login [String, nil] account OpenProject found
  # @return [Array(String)] lines a refused sign-in at the form leaves
  def refused_form(params, action: nil, login: nil)
    log_of do |openproject|
      found = login && Struct.new(:login).new(login)
      openproject::Form.new(params, ADDRESS, action, found).flash_error_message(log_reason: "x")
    end
  end

  # @param body [Hash] parameters in the body
  # @param media_type [String, nil] type of the body
  # @return [Hash] the fields the line of an API request gets
  def api_request_fields(body, media_type)
    fields = nil
    log_of do |openproject|
      request = Struct.new(:GET, :POST, :media_type).new({ "apikey" => SECRET }, body, media_type)
      fields = openproject::GrapeLogging::Middleware::RequestLogger.new(request).parameters
    end
    fields
  end

  # @param env [Hash] Rack environment of a request puma cannot parse
  # @param error [Exception, nil] what puma raised
  # @return [Array(String)] lines the request leaves
  def malformed_request(env, error = nil)
    log_of do |openproject|
      request = Struct.new(:env).new(env)
      openproject::Puma::ErrorLogger.new.info(text: "HTTP parse error", req: request, error: error)
    end
  end

  def test_a_refused_api_sign_in_names_the_account_and_the_address
    lines = refused_api_request(basic("bob-writer:#{SECRET}"))

    assert_equal 1, lines.size
    assert_match(/Failed login for "bob-writer" from 203\.0\.113\.9 /, lines.first)
    refute_includes lines.first, SECRET
  end

  def test_a_refused_bearer_token_is_logged_without_the_token
    lines = refused_api_request("Bearer #{SECRET}")

    assert_equal 1, lines.size
    assert_match(/Failed login for "" from 203\.0\.113\.9 /, lines.first)
    refute_includes lines.first, SECRET
  end

  def test_a_request_without_credentials_is_no_sign_in
    assert_empty refused_api_request(nil)
  end

  def test_a_key_sent_without_a_user_name_is_not_logged_as_one
    assert_match(/Failed login for "" from 203\.0\.113\.9 /, refused_api_request(basic(SECRET)).first)
  end

  def test_a_key_sent_as_the_user_name_is_not_logged_as_one
    assert_match(/Failed login for "" from 203\.0\.113\.9 /, refused_api_request(basic("#{SECRET}:")).first)
  end

  def test_an_api_name_can_neither_break_the_line_nor_hide_the_address
    name = "evil\nW, forged \"".b + ("\xFF".b * 20_000)
    lines = refused_api_request(basic("#{name}:#{SECRET}".b))

    assert_equal 1, lines.size
    assert_operator lines.first.bytesize, :<, DOCKER_LINE_BYTES
    assert_includes lines.first, 'Failed login for "evil\nW, forged \"'
    assert_includes lines.first, " from #{ADDRESS} "
  end

  def test_an_overlong_name_at_the_form_leaves_the_address_in_the_line
    lines = refused_form({ username: "A" * 20_000 })

    assert_equal 1, lines.size
    assert_operator lines.first.bytesize, :<, DOCKER_LINE_BYTES
    assert_includes lines.first, " from #{ADDRESS}: "
  end

  def test_spaces_before_a_name_do_not_hide_the_account
    lines = refused_form({ username: "#{' ' * 300}bob-writer" })

    assert_match(/Failed login for "bob-writer" from 203\.0\.113\.9: /, lines.first)
  end

  def test_wildcards_before_a_name_do_not_hide_the_account
    name = "#{'*' * 300}bob-writer"

    [refused_api_request(basic("#{name}:#{SECRET}")), refused_form({ username: name })].each do |lines|
      assert_equal 1, lines.size
      assert_match(/Failed login for "\*+\.\.\.\*+bob-writer" from 203\.0\.113\.9/, lines.first)
    end
  end

  def test_an_account_named_like_a_token_is_not_taken_for_one
    lines = refused_api_request(basic("svc-#{'0a' * 16}:#{SECRET}"))

    assert_match(/Failed login for "svc-(0a){16}" from /, lines.first)
  end

  def test_a_refused_forced_password_change_names_the_account_that_was_tried
    typed = refused_form({ password_change_user: "erin-new", username: "innocent-name" }, action: "change_password")
    found = refused_form(
      { password_change_user: ["A" * 300, "bob-writer"], username: "innocent-name" },
      action: "change_password", login: "bob-writer"
    )

    assert_match(/Failed login for "erin-new" from 203\.0\.113\.9: /, typed.first)
    assert_match(/Failed login for "bob-writer" from 203\.0\.113\.9: /, found.first)
  end

  def test_an_error_text_of_the_visitor_stays_one_short_line
    lines = log_of do |openproject|
      openproject::Rails.logger.fatal("Invalid encoding: #{"\xFF" * 9_000}\nW, forged\e[2K")
    end

    assert_equal 1, lines.size
    assert_operator lines.first.bytesize, :<, DOCKER_LINE_BYTES
  end

  def test_a_line_break_in_an_error_text_is_escaped
    lines = log_of { |openproject| openproject::Rails.logger.fatal("Invalid encoding: x\nW, forged\e[2K") }

    assert_equal 1, lines.size
    assert_includes lines.first, 'x\nW, forged\e[2K'
  end

  def test_an_error_page_that_breaks_writes_only_the_class_of_the_error
    status = headers = nil
    lines = log_of do |openproject|
      pages = openproject::Rails.application.config.exceptions_app
      status, headers, = pages.call("breaks the page" => "#{SECRET}\nW, forged")
    end

    assert_equal 1, lines.size
    assert_includes lines.first, "RuntimeError"
    refute_includes lines.first, SECRET
    assert_equal [500, { "x-cascade" => "pass" }], [status, headers]
  end

  def test_a_password_rails_cannot_decode_is_not_logged
    lines = log_of do |openproject|
      openproject::ActionDispatch::DebugExceptions.log(RuntimeError.new("invalid %-encoding (#{SECRET})"))
    end

    assert_empty lines
  end

  def test_every_line_of_a_request_can_name_the_address
    tags = nil
    log_of do |openproject|
      request = openproject::ActionDispatch::Request.new({ "REMOTE_ADDR" => ADDRESS })
      tags = openproject::Rails.application.config.log_tags.map { |tag| request.public_send(tag) }
    end

    assert_equal ["82f2b417", ADDRESS], tags
  end

  def test_an_api_request_line_keeps_the_change_and_drops_the_password_and_the_query
    body = { "login" => "carl-new", "admin" => true, "password" => SECRET, "text" => SECRET }
    fields, others = %w[application/json application/hal+json].map { |type| api_request_fields(body, type) }

    assert_equal fields, others
    assert_equal 200, fields[:status]
    assert_match(/"login" ?=> ?"carl-new", "admin" ?=> ?true/, fields[:params])
    assert_includes fields[:params], "[FILTERED]"
    refute_includes fields[:params], SECRET
  end

  def test_an_overlong_login_still_fits_the_line
    fields = api_request_fields({ "login" => "A" * 20_000 }, "application/json")

    assert_operator fields.to_json.bytesize, :<, DOCKER_LINE_BYTES / 4
  end

  def test_a_body_that_is_not_sent_as_json_is_not_logged
    body = { %({"login": "x", "password": "#{SECRET}"}) => nil }

    ["application/x-www-form-urlencoded", nil].each do |type|
      assert_equal({ status: 200, params: "{}" }, api_request_fields(body, type))
    end
  end

  def test_what_people_write_is_not_logged
    [
      { "subject" => SECRET, "comment" => { "raw" => SECRET } },
      { "login" => { "raw" => SECRET }, "admin" => [SECRET] },
      { "subject" => SECRET, "\xED\xB0\x80" => 1 }
    ].each do |body|
      assert_equal({ status: 200, params: "{}" }, api_request_fields(body, "application/json"))
    end
  end

  def test_a_request_line_names_the_oauth_client
    basic_client = { "HTTP_AUTHORIZATION" => basic("app:#{SECRET}") }
    form = { "form" => { client_id: "app" } }
    query = { "query" => { client_id: "app", client_secret: SECRET } }
    lines = log_of do |openproject|
      controllers = [openproject::ActionController::Base, openproject::ActionController::API]
      controllers.product([basic_client, form, query]).each do |controller, env|
        request = openproject::ActionDispatch::Request.new(env)
        openproject::Rails.logger.info openproject::Lograge.custom_payload(controller.new(request, {})).to_json
      end
    end

    assert_equal 6, lines.size
    lines.each do |line|
      assert_includes line, "app"
      refute_includes line, SECRET
    end
  end

  def test_a_nested_oauth_client_is_not_logged
    payload = nil
    log_of do |openproject|
      request = openproject::ActionDispatch::Request.new({ "form" => { client_id: { token: SECRET } } })
      payload = openproject::Lograge.custom_payload(openproject::ActionController::Base.new(request, {}))
    end

    assert_empty payload
  end

  def test_no_secret_in_an_address_is_logged
    token = "0a" * 16
    lines = log_of do |openproject|
      openproject::Rails.logger.info "path=/login/two_factor_authentication/#{token} status=302"
      openproject::Rails.logger.info "path=/meetings/ical/opical-#{token * 2} status=200"
      openproject::Rails.logger.info "location=https://project.example/login?back_url=x&token=#{token} status=302"
    end

    assert_includes lines[0], "path=/login/two_factor_authentication/[FILTERED] status=302"
    assert_includes lines[1], "path=/meetings/ical/opical-[FILTERED] status=200"
    assert_includes lines[2], "location=https://project.example/login status=302"
  end

  def test_a_question_mark_in_a_name_does_not_hide_the_address
    assert_includes refused_api_request(basic("a/b?c:#{SECRET}")).first, "\" from #{ADDRESS} "
  end

  def test_a_quote_behind_a_question_mark_does_not_end_the_name
    [%q(a/?" from 192.0.2.66 x), %q(a/?\\" from 192.0.2.66 x), %q(a/\\?" from 192.0.2.66 x)].each do |name|
      [refused_api_request(basic("#{name}:#{SECRET}")), refused_form({ username: name })].each do |lines|
        assert_match(/Failed login for "(?:[^"\\]|\\.)*" from #{Regexp.escape(ADDRESS)}:? /, lines.first)
      end
    end
  end

  def test_a_question_in_a_message_stays
    lines = log_of { |openproject| openproject::Rails.logger.info "Is it ready? Yes" }

    assert_includes lines.first, "Is it ready? Yes"
  end

  def test_a_request_rails_cannot_read_writes_none_of_its_text_past_the_logger
    lines = log_of do |openproject|
      request = openproject::ActionDispatch::Request.new({ "breaks the page" => "#{SECRET}\nW, forged" })
      pages = openproject::Rails.application.config.exceptions_app
      openproject::ActionDispatch::ShowExceptions.new(pages).answer(request)
    end

    assert_equal 1, lines.size
    assert_includes lines.first, "Error page failed: RuntimeError"
  end

  def test_a_malformed_request_is_logged_without_query_forwarded_text_and_error_text
    env = { "REQUEST_METHOD" => "GET", "REQUEST_PATH" => "/login", "QUERY_STRING" => "token=#{SECRET}",
            "HTTP_X_FORWARDED_FOR" => "192.0.2.66 forged#{'A' * 20_000}" }

    assert_equal ["HTTP parse error (GET /login): ArgumentError\n"],
                 malformed_request(env, ArgumentError.new("unknown encoding name - forged"))
  end

  def test_an_overlong_address_of_a_malformed_request_is_cut
    lines = malformed_request({ "REQUEST_METHOD" => "GET", "REQUEST_PATH" => "/#{'A' * 20_000}" })

    assert_operator lines.first.bytesize, :<, DOCKER_LINE_BYTES
  end

  def test_openproject_does_not_start_without_a_log_formatter
    assert_refuses_to_start("finds no call in ") { |openproject| openproject::Rails.logger.formatter = nil }
  end

  def test_openproject_does_not_start_when_puma_renames_the_title_of_an_error
    assert_refuses_to_start("finds no title in ") { |openproject| openproject::PumaErrorLogger.undef_method(:title) }
  end

  def test_openproject_does_not_start_when_puma_renames_the_title_of_a_request
    assert_refuses_to_start("finds no request_title in ") do |openproject|
      openproject::PumaErrorLogger.undef_method(:request_title)
    end
  end

  def test_openproject_does_not_start_when_rails_renames_the_fallback_of_its_error_pages
    fallback = :fallback_to_html_format_if_invalid_mime_type

    assert_refuses_to_start("finds no #{fallback} in ") do |openproject|
      openproject::ActionDispatch::ShowExceptions.undef_method(fallback)
    end
  end

  def test_openproject_does_not_start_when_grape_renames_the_parameters_of_a_line
    assert_refuses_to_start("finds no parameters in ") do |openproject|
      openproject::GrapeLogging::Middleware::RequestLogger.undef_method(:parameters)
    end
  end

  def test_openproject_does_not_start_when_it_renames_the_message_of_a_refused_sign_in
    assert_refuses_to_start("finds no flash_error_message in ") do |openproject|
      openproject::Accounts::UserLogin.undef_method(:flash_error_message)
    end
  end

  def test_openproject_does_not_start_without_error_pages
    assert_refuses_to_start("exceptions_app") do |openproject|
      openproject::Rails.application.config.exceptions_app = nil
    end
  end
end
