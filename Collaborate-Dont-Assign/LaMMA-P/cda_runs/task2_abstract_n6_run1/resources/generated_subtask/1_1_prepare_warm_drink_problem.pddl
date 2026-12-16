(define (problem prepare_warm_drink_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    kettle - object
    sink - object
    tap - object
    stove - object
    kitchenCounter - object
  )
  (:init
    (at robot2 kitchenCounter)
    (at-location kettle kitchenCounter)
    (at-location stove kitchen)
    (at-location tap sink)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-on stove)
      (hot Water InsideKettle)
    )
  )
)