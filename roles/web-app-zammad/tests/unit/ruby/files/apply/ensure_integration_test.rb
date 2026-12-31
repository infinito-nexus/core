# frozen_string_literal: true

require "json"
require "minitest/autorun"

class EnsureIntegrationTest < Minitest::Test
  SCRIPT = File.expand_path("../../../../../files/ruby/apply/ensure_integration.rb", __dir__)

  # The part of ActiveRecord the script uses, over a list per class.
  class Record
    class << self
      def table = @table ||= []
      def where(**wanted) = table.select { |row| wanted.all? { |name, value| row.public_send(name) == value } }
      def find_by(**wanted) = where(**wanted).first
      def find_by!(**wanted) = find_by(**wanted) || raise("nothing found for #{wanted}")
      def find_or_initialize_by(**wanted) = find_by(**wanted) || new(**wanted)
      def create!(**fields) = new(**fields).tap(&:save!)
    end

    attr_reader :id

    def initialize(**fields)
      @fields = {}
      assign_attributes(**fields)
    end

    def assign_attributes(**fields) = fields.each { |name, value| public_send("#{name}=", value) }
    def new_record? = !self.class.table.include?(self)
    def changed? = snapshot != @saved

    def save!
      self.class.table << self if new_record?
      @id = self.class.table.index(self) + 1
      @saved = snapshot
    end

    def respond_to_missing?(*) = true

    def method_missing(name, value = nil)
      name.end_with?("=") ? @fields[name.to_s.chomp("=").to_sym] = value : @fields[name]
    end

    private

    def snapshot = @fields.except(:roles, :permissions, :user, :access).inspect
  end

  States = Struct.new(:ids) do
    def pluck(_column) = ids
  end

  def models
    space = Module.new
    %i[Group Permission Role User Token].each { |name| space.const_set(name, Class.new(Record)) }
    space::User.define_method(:preferences) { @fields[:preferences] ||= {} }
    space::User.define_method(:roles) { @fields[:roles] ||= [] }
    space::User.define_method(:group_names_access_map) { @fields[:access] ||= {} }
    space::User.define_method(:group_names_access_map=) { |map| @fields[:access] = map }
    space::Token.define_method(:user_id) { user.id }
    space::Token.define_singleton_method(:create!) { |**fields| super(**fields, token: "chosen by Zammad") }
    space.const_set(:PasswordHash, Class.new { def self.verified?(stored, given) = stored == given })
    space.const_set(:UserInfo, Struct.new(:current_user_id).new)
    space.const_set(:Setting, Class.new { def self.get(name) = (@held ||= {})[name] })
    space::Setting.define_singleton_method(:set) { |name, value| (@held ||= {})[name] = value }
    space.const_set(:Ticket, Module.new)
    space::Ticket.const_set(:State, Class.new { def self.by_category(name) = States.new({ open: [2, 1], closed: [4] }.fetch(name)) })
    space
  end

  def setup
    @rails = models
    @rails::Permission.create!(name: "ticket.agent")
    { "Users" => true, "Workshop" => true, "Cellar" => false }.each { |name, active| @rails::Group.create!(name: name, active: active) }
  end

  def order(**changes)
    {
      account: { login: "sync", firstname: "Sync", lastname: "Tickets", email: "sync@example.org", password: "p" * 20 },
      role: { name: "Sync", permissions: ["ticket.agent"] },
      token: { name: "Sync", value: "t" * 64 },
      groups: ["Workshop"],
      every_group: false,
      access: %w[read change]
    }.merge(changes)
  end

  def run_script(**changes)
    ENV["ZAMMAD_INTEGRATION"] = JSON.generate(order(**changes))
    stdout, = capture_io { load(SCRIPT, @rails) }
    JSON.parse(stdout.lines.last)
  ensure
    ENV.delete("ZAMMAD_INTEGRATION")
  end

  def user = @rails::User.find_by(login: "sync")

  def test_a_first_run_makes_an_account_that_sees_the_named_group_only
    report = run_script
    assert report["changed"]
    assert_equal({ "Workshop" => 2 }, report["groups"])
    assert_equal({ "Workshop" => %w[change read] }, user.group_names_access_map)
    assert_equal [["Sync", ["ticket.agent"]]], user.roles.map { |role| [role.name, role.permissions.map(&:name)] }
  end

  def test_the_token_is_the_one_of_the_order
    run_script
    token = @rails::Token.find_by(name: "Sync")
    assert_equal ["t" * 64, user.id, true], [token.token, token.user_id, token.persistent]
    assert_equal({ "permission" => ["ticket.agent"] }, token.preferences)
    assert @rails::Setting.get("api_token_access")
  end

  def test_a_second_run_changes_nothing
    run_script
    refute run_script["changed"]
  end

  def test_an_order_without_a_group_takes_every_group_away
    run_script
    assert_equal({}, run_script(groups: [])["groups"])
    assert_equal({}, user.group_names_access_map)
  end

  def test_an_order_for_every_group_gives_every_active_one
    assert_equal %w[Users Workshop], run_script(groups: [], every_group: true)["groups"].keys
    assert_equal %w[Users Workshop], user.group_names_access_map.keys
  end

  def test_a_group_that_is_no_longer_named_is_left
    run_script(groups: %w[Users Workshop])
    assert run_script["changed"]
    assert_equal ["Workshop"], user.group_names_access_map.keys
  end

  def test_the_account_of_a_person_is_never_taken_over
    [{ password: "their own" }, { password: "" }, {}].each do |origin|
      @rails::User.table.clear
      person = @rails::User.create!(login: "sync", firstname: "Dora", **origin)

      refusal = assert_raises(SystemExit) { run_script }

      assert_includes refusal.message, "the account sync belongs to a person"
      assert_equal ["Dora", [], {}], [person.firstname, person.roles, person.group_names_access_map]
      assert_empty @rails::Role.table + @rails::Token.table
      assert_nil @rails::Setting.get("api_token_access")
    end
  end

  def test_the_account_of_the_sync_is_known_by_its_token_or_by_its_password
    run_script
    account = { login: "sync", firstname: "Sync", lastname: "Tickets", email: "sync@example.org", password: "q" * 20 }
    refute run_script(account: account)["changed"]
    assert_equal "p" * 20, user.password
    assert run_script(token: { name: "Sync", value: "u" * 64 })["changed"]
    assert_equal ["u" * 64], @rails::Token.table.map(&:token)
  end

  def test_a_rotation_of_the_token_and_the_password_reaches_the_account
    run_script
    rotated = {
      account: { login: "sync", firstname: "Sync", lastname: "Tickets", email: "sync@example.org", password: "q" * 20 },
      token: { name: "Sync", value: "u" * 64 }
    }
    assert run_script(**rotated)["changed"]
    assert_equal ["q" * 20, ["u" * 64]], [user.password, @rails::Token.table.map(&:token)]
    refute run_script(**rotated)["changed"]
  end

  def test_an_unknown_or_inactive_group_stops_the_run_before_it_writes
    refusal = assert_raises(SystemExit) { run_script(groups: %w[Users Cellar]) }
    assert_includes refusal.message, "Cellar"
    assert_nil user
  end

  def test_a_role_somebody_added_is_taken_away
    run_script
    user.roles = [*user.roles, @rails::Role.create!(name: "Admin", permissions: [])]
    assert run_script["changed"]
    assert_equal ["Sync"], user.roles.map(&:name)
  end

  def test_an_account_somebody_locked_is_active_again
    run_script
    user.active = false
    user.save!
    assert run_script["changed"]
    assert user.active
  end

  def test_the_account_gets_no_mail_about_tickets
    run_script
    assert_equal({ "matrix" => {} }, user.preferences[:notification_config])
  end

  def test_the_open_states_are_named
    assert_equal [1, 2], run_script["states"]
  end
end
