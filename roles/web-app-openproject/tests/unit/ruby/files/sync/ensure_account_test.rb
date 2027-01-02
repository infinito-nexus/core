# frozen_string_literal: true

require "json"
require "minitest/autorun"

class EnsureAccountTest < Minitest::Test
  SCRIPT = File.expand_path("../../../../../files/ruby/sync/ensure_account.rb", __dir__)
  STATUSES = [1, 2, 3].freeze

  # The part of ActiveRecord the script uses, over a list per class.
  class Record
    class << self
      def table = @table ||= []
      def all = Relation.new(table, table)
      def find_by(**wanted) = where(**wanted).first
      def where(**wanted) = all.where(**wanted)

      def create!(**fields)
        new(**fields).tap(&:save!)
      end
    end

    attr_reader :id

    def initialize(**fields)
      @fields = {}
      assign_attributes(**fields)
      @changed = false
    end

    def assign_attributes(**fields) = fields.each { |name, value| public_send("#{name}=", value) }
    def new_record? = !self.class.table.include?(self)
    def changed? = @changed
    def destroy! = self.class.table.delete(self)

    def save!
      if new_record?
        self.class.table << self
        @id = self.class.table.size
      end
      @changed = false
    end

    def respond_to_missing?(*) = true

    def method_missing(name, value = nil)
      return @fields[name] unless name.end_with?("=")

      field = name.to_s.chomp("=").to_sym
      @changed ||= @fields[field] != value
      @fields[field] = value
    end
  end

  class Relation < Array
    def initialize(rows, table)
      super(rows)
      @table = table
    end

    def where(**wanted)
      rows = select { |row| wanted.all? { |name, value| Array(value).include?(row.public_send(name)) } }
      Relation.new(rows, @table)
    end

    def destroy_all = each { |row| @table.delete(row) }
    def pluck(*names) = map { |row| names.one? ? row.public_send(names.first) : names.map { |name| row.public_send(name) } }
  end

  Transitions = Struct.new(:rows) do
    def where(role_id:) = Relation.new(rows.select { |row| row.role.id == role_id }, rows)
    def create!(**fields) = rows << Struct.new(*fields.keys).new(*fields.values)
  end
  Flow = Struct.new(:status_transitions) do
    def statuses = Relation.new(STATUSES.map { |id| Struct.new(:id).new(id) }, [])
  end

  def models
    space = Module.new
    %i[Project ProjectType Type User Member ProjectRole].each { |name| space.const_set(name, Class.new(Record)) }
    space::User.define_singleton_method(:active) { where(status: :active) }
    space::User.define_method(:activate) { self.status = :active }
    space::User.define_method(:uses_external_authentication?) { external == true }
    space::User.define_method(:check_password?) do |plain|
      raise "the directory was asked for the password of #{login}" if ldap_auth_source_id

      !password.nil? && password == plain
    end
    space::Member.define_method(:project_id) { project&.id }
    space::Member.define_method(:user_id) { principal.id }
    space.const_set(:Workflow, Struct.new(:all).new([Flow.new(Transitions.new([]))]))

    token = Class.new(Record) do
      def self.hash_function(plain) = "hash of #{plain}"
      def self.find_by_plaintext_value(plain) = find_by(value: hash_function(plain))
    end
    token.define_method(:user_id) { user.id }
    space.const_set(:Token, Module.new.tap { |inner| inner.const_set(:API, token) })

    hook = Class.new(Record) do
      attr_writer :event_names, :project_ids

      def event_names = @event_names || []
      def project_ids = @project_ids || []

      def save!
        raise "null value in column description" if description.nil?

        super
      end
    end
    space.const_set(:Webhooks, Module.new.tap { |inner| inner.const_set(:Webhook, hook) })
    space
  end

  def setup
    @rails = models
    @garden = @rails::Project.create!(identifier: "garden")
    @kitchen = @rails::Project.create!(identifier: "kitchen")
  end

  def named(*identifiers) = identifiers.to_h { |identifier| [identifier, {}] }

  def order(**changes)
    {
      account: { login: "sync", firstname: "Sync", lastname: "Taiga", mail: "sync@example.org", password: "p" * 20 },
      token: { name: "sync", value: "t" * 64 },
      role: { name: "Sync", permissions: %w[view_work_packages change_work_package_status] },
      projects: named("garden"),
      webhook: { name: "Sync", url: "https://engine.example/hooks/a-b", secret: "s", events: ["work_package:created"] },
      people: []
    }.merge(changes)
  end

  def run_script(**changes)
    ENV["OPENPROJECT_SYNC"] = JSON.generate(order(**changes))
    stdout, = capture_io { load(SCRIPT, @rails) }
    JSON.parse(stdout.lines.last)
  ensure
    ENV.delete("OPENPROJECT_SYNC")
  end

  def user = @rails::User.find_by(login: "sync")
  def projects_of_the_account = @rails::Member.where(user_id: user.id).map { |member| member.project.identifier }

  def test_a_first_run_makes_the_account_a_plain_member_of_the_named_project
    assert run_script["changed"]
    assert_equal false, user.admin
    assert_equal "en", user.language
    assert_equal ["garden"], projects_of_the_account
    assert_equal user.id, @rails::Token::API.find_by_plaintext_value("t" * 64).user_id
    assert_equal [@garden.id], @rails::Webhooks::Webhook.find_by(name: "Sync").project_ids
  end

  def test_a_second_run_changes_nothing
    run_script
    refute run_script["changed"]
  end

  def test_the_role_may_go_from_every_status_to_every_other_one
    run_script
    pairs = @rails::Workflow.all.first.status_transitions.rows.map { |row| [row.old_status_id, row.new_status_id] }
    assert_equal STATUSES.permutation(2).to_a.sort, pairs.sort
  end

  def test_a_role_that_may_not_change_a_status_gets_no_way_to
    run_script(role: { name: "Sync", permissions: %w[add_work_packages] })
    assert_empty @rails::Workflow.all.first.status_transitions.rows
  end

  def test_a_sync_without_notices_gets_no_webhook
    assert run_script(webhook: nil)["changed"]
    assert_empty @rails::Webhooks::Webhook.table
    assert_equal ["garden"], projects_of_the_account
  end

  def test_an_account_somebody_made_an_administrator_loses_the_flag
    run_script
    user.admin = true
    user.save!
    assert run_script["changed"]
    assert_equal false, user.admin
  end

  def test_a_project_that_is_no_longer_named_is_left
    run_script(projects: named("garden", "kitchen"))
    assert_equal %w[garden kitchen], projects_of_the_account
    run_script
    assert_equal ["garden"], projects_of_the_account
    assert_equal [@garden.id], @rails::Webhooks::Webhook.find_by(name: "Sync").project_ids
  end

  def test_a_second_role_in_the_project_is_taken_away
    run_script
    member = @rails::Member.where(user_id: user.id).first
    member.roles = [*member.roles, @rails::ProjectRole.create!(name: "Manager")]
    run_script
    assert_equal [["Sync"]], @rails::Member.where(user_id: user.id).map { |entry| entry.roles.map(&:name) }
  end

  def test_the_account_of_a_person_is_never_taken_over
    trial = { trial: { name: "Trial" } }
    [
      { password: "their own" },
      { password: "p" * 20, ldap_auth_source_id: 1 },
      { password: "p" * 20, external: true }
    ].each do |origin|
      @rails = models
      person = @rails::User.create!(login: "sync", firstname: "Dora", admin: true, **origin)
      key = @rails::Token::API.create!(user: person, value: "hash of theirs")
      home = @rails::Member.create!(project: @kitchen, principal: person, roles: [])

      refusal = assert_raises(SystemExit) { run_script(projects: trial) }

      assert_includes refusal.message, "the account sync belongs to a person"
      assert_equal ["Dora", true, false], [person.firstname, person.admin, person.changed?]
      assert_equal [[key], [home]], [@rails::Token::API.table, @rails::Member.table]
      assert_empty [@rails::Project, @rails::ProjectRole, @rails::Webhooks::Webhook].flat_map(&:table)
    end
  end

  def test_the_account_of_the_sync_is_known_by_its_token_or_by_its_password
    run_script
    account = { login: "sync", firstname: "Sync", lastname: "Taiga", mail: "sync@example.org", password: "q" * 20 }
    refute run_script(account: account)["changed"]
    assert_equal "p" * 20, user.password
    assert run_script(token: { name: "sync", value: "u" * 64 })["changed"]
    assert_equal ["hash of #{'u' * 64}"], @rails::Token::API.table.map(&:value)
  end

  def test_a_rotation_of_the_token_and_the_password_reaches_the_account
    run_script
    rotated = {
      account: { login: "sync", firstname: "Sync", lastname: "Taiga", mail: "sync@example.org", password: "q" * 20 },
      token: { name: "sync", value: "u" * 64 }
    }
    assert run_script(**rotated)["changed"]
    assert_equal ["q" * 20, ["hash of #{'u' * 64}"]], [user.password, @rails::Token::API.table.map(&:value)]
    refute run_script(**rotated)["changed"]
  end

  def test_an_unknown_project_stops_the_run_before_it_writes
    refusal = assert_raises(SystemExit) { run_script(projects: named("garden", "nowhere")) }
    assert_includes refusal.message, "nowhere"
    assert_nil user
  end

  def test_a_missing_project_with_a_name_is_made_once
    trial = { trial: { name: "Trial" } }
    assert run_script(projects: trial)["changed"]
    refute run_script(projects: trial)["changed"]
    made = @rails::Project.where(identifier: "trial")
    assert_equal [["Trial", false]], made.map { |project| [project.name, project.public] }
    assert_equal ["trial"], projects_of_the_account
  end

  def test_a_project_that_exists_keeps_its_name_and_its_visibility
    @garden.assign_attributes(name: "Garden", public: false)
    run_script(projects: { garden: { name: "Other", public: true } })
    assert_equal ["Garden", false], [@garden.name, @garden.public]
  end

  def test_only_people_who_sign_in_through_the_realm_are_named
    { "anna" => { ldap_auth_source_id: 1 }, "bert" => {}, "carl" => { external: true } }.each do |login, origin|
      @rails::User.create!(login: login, status: :active, **origin)
    end
    @rails::User.create!(login: "dora", status: :locked, external: true)
    people = run_script(people: %w[anna bert carl dora].map { |name| { username: name } })["people"]
    assert_equal %w[anna carl], people.keys.sort
  end
end
