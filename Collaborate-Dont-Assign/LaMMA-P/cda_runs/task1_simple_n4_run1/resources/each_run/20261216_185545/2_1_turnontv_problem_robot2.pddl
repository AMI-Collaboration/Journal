(define (problem turnontv_problem_robot2)
  (:domain robot2)
  (:objects
    robot2 - robot
    tv - object
    livingroom - object
  )
  (:init
    (at robot2 livingroom)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-on robot2 tv)
    )
  )
)