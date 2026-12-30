# nocheck: mirrored-unit-test - runs in the console of a booted Discourse
open_to_all = Category.where(read_restricted: false)
category =
  open_to_all.find_by(id: SiteSetting.default_composer_category.to_i) ||
    open_to_all.order(:position, :id).first
abort "Discourse has no category that everyone may read; create one, then redeploy" unless category
puts category.id
